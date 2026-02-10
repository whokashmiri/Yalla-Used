from __future__ import annotations

import re
import json
import asyncio
from typing import Any, Dict
from datetime import datetime, timezone

from ..utils.log import log
from ..utils.nodriver_unwrap import unwrap_remote

AD_ID_RE = re.compile(r"(?:-|car-title-)(\d{5,})")


def extract_ad_id(url: str) -> str:
    if not url:
        return ""
    m = AD_ID_RE.search(url)
    return m.group(1) if m else ""


# -----------------------------
# JS helpers
# -----------------------------
JS_EXTRACT_DETAIL = r"""
(() => {
  const txt = (el) => (el ? (el.innerText || el.textContent || "").trim() : "");
  const normSpace = (s) => (s || "").replace(/\s+/g, " ").trim();

  // Breadcrumbs
  const breadcrumbs = [];
  const nav =
    document.querySelector('nav[aria-label="Breadcrumb"]') ||
    document.querySelector("nav.breadcrumbs") ||
    document.querySelector("nav[dir] .breadcrumbs") ||
    null;

  if (nav) {
    const lis = nav.querySelectorAll("ol li");
    for (const li of lis) {
      const bdi = li.querySelector("bdi");
      const a = li.querySelector("a");
      const span = li.querySelector("span");
      const label = normSpace(txt(bdi) || txt(a) || txt(span) || txt(li));
      if (label) breadcrumbs.push(label);
    }
  }

  // Title
  let title = "";
  const h1s = Array.from(document.querySelectorAll("h1"));
  const h1 = h1s.find(x => normSpace(txt(x)).length >= 3) || null;
  title = normSpace(txt(h1));

  // Price
  let priceText = "";
  const priceCandidates = Array.from(document.querySelectorAll("div"))
    .filter(d => /text-3xl/.test(d.className || "") && /font-bold/.test(d.className || ""))
    .map(d => normSpace(txt(d)))
    .filter(t => /ريال/.test(t) && /\d/.test(t));

  if (priceCandidates.length) priceText = priceCandidates[0];

  if (!priceText) {
    const anyPrice = Array.from(document.querySelectorAll("div"))
      .map(d => ({ el: d, t: normSpace(txt(d)) }))
      .find(x => /ريال/.test(x.t) && /\d/.test(x.t) && (x.el.className || "").includes("font-bold"));
    priceText = anyPrice ? anyPrice.t : "";
  }

  // Monthly
  let monthlyText = "";
  const monthlySpan =
    document.querySelector('[data-slot="tooltip-trigger"] span.text-sm.text-gray-600') ||
    Array.from(document.querySelectorAll("span")).find(s => {
      const t = normSpace(txt(s));
      return /شهرياً/.test(t) && /ريال/.test(t) && /\d/.test(t);
    }) || null;

  monthlyText = normSpace(txt(monthlySpan));

  // Images
  const imgs = document.querySelectorAll(
    "div.image-carousel img[src], .embla__slide img[src], .embla-thumb__container img[src], .embla img[src]"
  );

  const images = [];
  const seen = new Set();
  for (const img of imgs) {
    const src = (img.getAttribute("src") || "").trim();
    if (!src) continue;
    if (seen.has(src)) continue;
    seen.add(src);
    images.push(src);
  }

  return { breadcrumbs, title, priceText, monthlyText, images };
})()
"""


JS_READ_LOCATION = r"""
(() => {
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();

  const d = document.querySelector("div.flex.items-center.justify-center.text-gray-600.capitalize");
  if (d) {
    const span = d.querySelector("span");
    if (span) {
      const v = norm(span.textContent);
      if (v) return v;
    }
  }

  const icons = Array.from(document.querySelectorAll("svg.lucide-map-pin, svg[data-lucide='map-pin']"));
  for (const svg of icons) {
    const p = svg.closest("div") || svg.parentElement;
    if (!p) continue;
    const s = p.querySelector("span");
    if (!s) continue;
    const v = norm(s.textContent);
    if (v) return v;
  }

  return "";
})()
"""


JS_SCROLL_TO_PHONE_CTA = r"""
(() => {
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();

  let btn =
    document.querySelector('button[aria-label="Phone"]') ||
    document.querySelector('button[data-gtm-event="phone_call_click"]') ||
    Array.from(document.querySelectorAll("button")).find(b => norm(b.innerText).includes("عرض الرقم")) ||
    null;

  if (!btn) {
    btn =
      document.querySelector('[data-gtm-event="phone_call_click"]') ||
      Array.from(document.querySelectorAll("a,div")).find(x => norm(x.innerText).includes("عرض الرقم")) ||
      null;
  }

  if (!btn) return { ok:false, reason:"no_cta" };
  try { btn.scrollIntoView({block:"center", inline:"center"}); } catch(e) {}
  return { ok:true };
})()
"""


JS_CLICK_PHONE = r"""
(() => {
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();

  const buttons = Array.from(document.querySelectorAll("button"));
  let btn =
    document.querySelector('button[aria-label="Phone"]') ||
    buttons.find(b => (b.getAttribute("data-gtm-event") || "") === "phone_call_click") ||
    buttons.find(b => /show number/i.test(b.getAttribute("data-cta-label") || "")) ||
    buttons.find(b => norm(b.innerText).includes("عرض الرقم")) ||
    null;

  if (!btn) {
    const el =
      document.querySelector('[data-gtm-event="phone_call_click"]') ||
      Array.from(document.querySelectorAll("a,div")).find(x => norm(x.innerText).includes("عرض الرقم")) ||
      null;
    if (el) btn = el;
  }

  if (!btn) return { clicked:false, reason:"no_button" };

  try { btn.scrollIntoView({block:"center", inline:"center"}); } catch(e) {}

  try {
    btn.dispatchEvent(new MouseEvent("click", { bubbles:true, cancelable:true, view:window }));
  } catch(e) {
    try { btn.click(); } catch(e2) {}
  }

  return { clicked:true };
})()
"""


JS_READ_PHONE = r"""
(() => {
  const txt = (el) => (el ? (el.innerText || el.textContent || "").trim() : "");
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();

  const extract = (s) => {
    const t = norm(s);

    let m = t.match(/05\d{8}/);
    if (m) return m[0];

    m = t.match(/\+?966\s?5\d{8}/);
    if (m) return m[0].replace(/\s+/g, "");

    m = t.match(/0?5[\s-]?\d{2}[\s-]?\d{3}[\s-]?\d{3}/);
    if (m) return m[0].replace(/[\s-]/g, "");

    return "";
  };

  const tel = document.querySelector('a[href^="tel:"]');
  if (tel) {
    const href = (tel.getAttribute("href") || "").replace(/^tel:/, "").trim();
    const got = extract(href) || extract(txt(tel));
    if (got) return { phone: got, where: "tel" };
  }

  const dialog =
    document.querySelector('[role="dialog"]') ||
    document.querySelector('[data-state="open"][role="dialog"]') ||
    document.querySelector('.radix-dialog-content') ||
    null;

  if (dialog) {
    const got = extract(txt(dialog));
    if (got) return { phone: got, where: "dialog" };
  }

  const cta =
    document.querySelector('button[aria-label="Phone"]') ||
    document.querySelector('button[data-gtm-event="phone_call_click"]') ||
    null;

  if (cta) {
    const got = extract(txt(cta));
    if (got) return { phone: got, where: "cta" };
  }

  const top = document.querySelector("main") || document.body;
  const got = extract(top ? top.innerText : "");
  if (got) return { phone: got, where: "page" };

  return { phone: "", where: "" };
})()
"""


JS_SCROLL_TO_HIGHLIGHTS = r"""
(() => {
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
  const hs = Array.from(document.querySelectorAll("h2,h3,[data-slot='card-title']"));
  const t =
    hs.find(x => norm(x.textContent) === "أهم مواصفات السيارة") ||
    hs.find(x => norm(x.textContent).includes("أهم مواصفات السيارة")) ||
    null;

  if (!t) return { ok:false, reason:"no_title" };
  try { t.scrollIntoView({block:"center", inline:"center"}); } catch(e) {}
  return { ok:true };
})()
"""


# ✅ KEY FIX: return JSON STRING (not arrays) to bypass nodriver unwrap issues
JS_READ_HIGHLIGHTS_JSON = r"""
(() => {
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();

  const readFromGrid = (grid) => {
    if (!grid) return [];
    const tiles = Array.from(grid.querySelectorAll("div.space-y-3"));
    if (!tiles.length) return [];

    const out = [];
    for (const t of tiles) {
      const labelEl =
        t.querySelector('div.mb-1.text-sm.text-gray-600.capitalize[title]') ||
        t.querySelector('div.text-sm.text-gray-600.capitalize[title]') ||
        t.querySelector('div.mb-1.text-sm[title]') ||
        t.querySelector('div.text-sm[title]') ||
        null;

      const valueEl =
        t.querySelector('div.text-base.font-semibold.text-gray-900[title]') ||
        t.querySelector('div.text-base.font-semibold[title]') ||
        t.querySelector('div.text-base[title]') ||
        null;

      if (!labelEl || !valueEl) continue;

      const k = norm(labelEl.getAttribute("title") || labelEl.textContent);
      const v = norm(valueEl.getAttribute("title") || valueEl.textContent);

      if (k) out.push([k, v]);
    }
    return out;
  };

  // Prefer exact section
  const hs = Array.from(document.querySelectorAll("h2,h3,[data-slot='card-title']"));
  const h =
    hs.find(x => norm(x.textContent) === "أهم مواصفات السيارة") ||
    hs.find(x => norm(x.textContent).includes("أهم مواصفات السيارة")) ||
    null;

  if (h) {
    const root = h.closest('div[data-slot="card-content"]') || h.parentElement;
    const grid = root ? (root.querySelector("div.grid") || null) : null;
    const pairs = readFromGrid(grid);
    if (pairs.length >= 3) return JSON.stringify(pairs);
  }

  // Fallback scan
  const grids = Array.from(document.querySelectorAll("div.grid"));
  let bestPairs = [];
  let bestScore = 0;

  for (const g of grids) {
    const tiles = g.querySelectorAll("div.space-y-3");
    if (tiles.length < 4) continue;

    const labelCount = g.querySelectorAll("div.text-sm[title], div.mb-1[title]").length;
    const valueCount = g.querySelectorAll("div.text-base[title], div.font-semibold[title]").length;
    if (labelCount < 4 || valueCount < 4) continue;

    const pairs = readFromGrid(g);
    if (pairs.length > bestScore) {
      bestScore = pairs.length;
      bestPairs = pairs;
    }
  }

  return JSON.stringify(bestPairs);
})()
"""


JS_READ_SEO_DESCRIPTION_HTML = r"""
(() => {
  const el = document.querySelector("div.seo-section");
  if (!el) return "";
  return (el.innerHTML || "").trim(); // keep <br>
})()
"""


async def scrape_detail_page(tab: Any, url: str) -> Dict:
    # Wait for body
    try:
        await tab.wait_for("body", timeout=45)
    except Exception:
        pass

    # Hydration / render
    data: Dict[str, Any] = {}
    for _ in range(6):
        try:
            data = unwrap_remote(await tab.evaluate(JS_EXTRACT_DETAIL))
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}

        if (data.get("title") or "").strip():
            break

        await asyncio.sleep(0.5)

    # ---- normalize types ----
    breadcrumbs = data.get("breadcrumbs")
    if not isinstance(breadcrumbs, list):
        breadcrumbs = []

    images = data.get("images")
    if not isinstance(images, list):
        images = []

    title = data.get("title")
    if not isinstance(title, str):
        title = ""

    price_text = data.get("priceText")
    if not isinstance(price_text, str):
        price_text = ""

    monthly_text = data.get("monthlyText")
    if not isinstance(monthly_text, str):
        monthly_text = ""

    # Location
    location = ""
    try:
        location = (unwrap_remote(await tab.evaluate(JS_READ_LOCATION)) or "").strip()
    except Exception:
        location = ""

    # Phone
    phone = ""
    try:
        _ = unwrap_remote(await tab.evaluate(JS_SCROLL_TO_PHONE_CTA))
        await asyncio.sleep(0.3)

        for _attempt in range(3):
            click_res = unwrap_remote(await tab.evaluate(JS_CLICK_PHONE))
            if not (isinstance(click_res, dict) and click_res.get("clicked")):
                await asyncio.sleep(0.5)
                continue

            for _ in range(24):  # 12s
                await asyncio.sleep(0.5)
                read_res = unwrap_remote(await tab.evaluate(JS_READ_PHONE))
                if isinstance(read_res, dict):
                    phone = (read_res.get("phone") or "").strip()
                    if phone:
                        break
            if phone:
                break

            try:
                await tab.evaluate("window.scrollBy(0, 250)")
            except Exception:
                pass
            await asyncio.sleep(0.6)
    except Exception:
        phone = ""

    # ✅ Highlights (JSON string -> json.loads)
    highlights: Dict[str, str] = {}
    try:
        _ = unwrap_remote(await tab.evaluate(JS_SCROLL_TO_HIGHLIGHTS))
        await asyncio.sleep(0.8)
    except Exception:
        pass

    for attempt in range(10):
        try:
            raw = unwrap_remote(await tab.evaluate(JS_READ_HIGHLIGHTS_JSON))
            if not isinstance(raw, str):
                raw = str(raw or "")

            pairs = json.loads(raw) if raw.strip() else []
            if not isinstance(pairs, list):
                pairs = []

            temp: Dict[str, str] = {}
            for kv in pairs:
                if isinstance(kv, (list, tuple)) and len(kv) == 2:
                    k = str(kv[0]).strip()
                    v = str(kv[1]).strip()
                    if k:
                        temp[k] = v

            if temp:
                highlights = temp
                log("highlights", f"✓ Extracted {len(highlights)} highlights")
                break
        except Exception as e:
            log("highlights", f"Attempt {attempt + 1}/10 error: {e}")

        try:
            await tab.evaluate("window.scrollBy(0, 350)")
        except Exception:
            pass
        await asyncio.sleep(0.6)

    # SEO description
    seo_description_html = ""
    try:
        seo_description_html = (unwrap_remote(await tab.evaluate(JS_READ_SEO_DESCRIPTION_HTML)) or "").strip()
    except Exception:
        seo_description_html = ""

    doc = {
        "url": url,
        "adId": extract_ad_id(url),
        "breadcrumbs": breadcrumbs,
        "title": title,
        "price": price_text,
        "monthly": monthly_text,
        "location": location or "",
        "phone": phone,
        "images": images,
        "highlights": highlights,            # ✅ WILL NOW BE FILLED
        "description": seo_description_html,
        "scrapedAt": datetime.now(timezone.utc).isoformat(),
    }

    imgs_count = len(doc.get("images") or [])
    highlights_count = len(doc.get("highlights") or {})

    log(
        "detail",
        f"adId={doc['adId'] or 'N/A'} imgs={imgs_count} phone={'yes' if doc.get('phone') else 'no'} highlights={highlights_count}",
    )
    return doc
