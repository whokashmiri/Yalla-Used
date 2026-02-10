from __future__ import annotations

import asyncio
import os
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse

from dotenv import load_dotenv

from .utils.log import log
from .utils.concurrency import run_with_concurrency
from .db.mongo import upsert_doc, exists_id
from .scraper.search import scrape_search_page, SECTION_ARIA_LABELS
from .scraper.detail import scrape_detail_page

import nodriver as nd


def set_page(url: str, page: int) -> str:
    u = urlparse(url)
    qs = parse_qs(u.query)
    qs["page"] = [str(page)]
    new_query = urlencode(qs, doseq=True)
    return urlunparse((u.scheme, u.netloc, u.path, u.params, new_query, u.fragment))


async def open_tab(browser: nd.Browser, url: str, prefer_new_tab: bool = True):
    """
    Open url in a tab (compatible with multiple nodriver versions).
    """
    if prefer_new_tab:
        try:
            return await browser.get(url, new_tab=True)
        except Exception:
            pass

        try:
            new_tab_fn = getattr(browser, "new_tab", None)
            if callable(new_tab_fn):
                tab = await new_tab_fn()
                await tab.get(url)
                return tab
        except Exception:
            pass

    return await browser.get(url)


async def one_run(browser: nd.Browser, keeper: Any, start_url: str, max_pages: int, concurrency: int, stop_after_existing: int):
    """
    One full sweep over pages.
    Stop early if we hit `stop_after_existing` consecutive ads that already exist in DB.
    """
    seen_urls = set()
    total_ok = 0
    total_all = 0
    consecutive_existing = 0

    for page in range(1, max_pages + 1):
        page_url = set_page(start_url, page)
        log("boot", f"Opening search page: {page_url}")

        try:
            await keeper.get(page_url)
        except Exception:
            keeper = await open_tab(browser, page_url, prefer_new_tab=True)

        cards = await scrape_search_page(keeper, labels=SECTION_ARIA_LABELS)

        hrefs = []
        for c in cards:
            if isinstance(c, list):
                c = dict(c)
            href = (c.get("href") or "").strip() if isinstance(c, dict) else ""
            if href and href not in seen_urls:
                hrefs.append(href)
                seen_urls.add(href)

        if not hrefs:
            log("boot", f"No new URLs on page={page}. Stopping pagination.")
            break

        log("boot", f"Unique detail URLs to scrape (page={page}): {len(hrefs)}")

        async def worker(url: str):
            nonlocal consecutive_existing

            # quick “already scraped?” check (by adId in URL, or url fallback)
            # adId is in URL like ...-2089220?...
            # If extract fails, exists_id(url=url) still works.
            from .scraper.detail import extract_ad_id  # avoid circular at import time

            ad_id = extract_ad_id(url)
            if exists_id(ad_id=ad_id, url=url):
                consecutive_existing += 1
                log("skip", f"EXISTS ({consecutive_existing}/{stop_after_existing}) adId={ad_id or 'N/A'}")
                return {"url": url, "ok": True, "skipped": True, "adId": ad_id}

            # reset streak because we found something not in DB
            consecutive_existing = 0

            t = await open_tab(browser, url, prefer_new_tab=True)
            try:
                doc = await scrape_detail_page(t, url)
                upsert_doc(doc)
                return {"url": url, "ok": True, "skipped": False, "adId": doc.get("adId")}
            except Exception as e:
                log("err", f"Failed detail {url}: {e}")
                return {"url": url, "ok": False, "error": str(e)}
            finally:
                try:
                    await t.close()
                except Exception:
                    pass

        results = await run_with_concurrency(hrefs, concurrency, worker)
        ok = sum(1 for r in results if r.get("ok"))
        total_ok += ok
        total_all += len(results)

        log("page", f"page={page} ok={ok}/{len(results)} total_ok={total_ok}/{total_all}")

        # ✅ stop this run early if we hit 5 consecutive existing ads
        if consecutive_existing >= stop_after_existing:
            log("boot", f"Stop early: hit {consecutive_existing} consecutive existing ads. End of this run.")
            break

    return {"total_ok": total_ok, "total_all": total_all}


async def main():
    load_dotenv()

    start_url = os.environ.get("START_URL", "https://ksa.yallamotor.com/ar/used-cars/search?page=1").strip()
    headless = os.environ.get("HEADLESS", "false").strip().lower() in ("1", "true", "yes", "y")
    concurrency = int(os.environ.get("DETAIL_CONCURRENCY", "3") or "3")
    max_pages = int(os.environ.get("MAX_PAGES", "50") or "50")

    # ✅ controls for the forever loop
    sleep_hours = float(os.environ.get("LOOP_SLEEP_HOURS", "24") or "24")
    stop_after_existing = int(os.environ.get("STOP_AFTER_EXISTING", "5") or "5")

    log("boot", f"Starting browser headless={headless}")
    browser = await nd.start(headless=headless)

    # Keep ONE keeper tab always open (prevents StopIteration in some nodriver builds)
    keeper = await open_tab(browser, "about:blank", prefer_new_tab=True)

    try:
        run_idx = 0
        while True:
            run_idx += 1
            log("boot", f"=== RUN #{run_idx} START ===")

            summary = await one_run(
                browser=browser,
                keeper=keeper,
                start_url=start_url,
                max_pages=max_pages,
                concurrency=concurrency,
                stop_after_existing=stop_after_existing,
            )

            log("done", f"=== RUN #{run_idx} DONE total_ok={summary['total_ok']}/{summary['total_all']} ===")

            # ✅ wait 24 hours then repeat
            sleep_seconds = int(sleep_hours * 3600)
            log("boot", f"Sleeping for {sleep_hours} hours...")
            await asyncio.sleep(sleep_seconds)

    finally:
        try:
            await keeper.close()
        except Exception:
            pass
        try:
            await browser.close()
        except Exception:
            pass


if __name__ == "__main__":
    asyncio.run(main())
