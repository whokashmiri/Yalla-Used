from __future__ import annotations

import asyncio
from typing import Any, List

from ..utils.log import log
from ..utils.nodriver_unwrap import unwrap_remote


SECTION_ARIA_LABELS = [
    "سيارات مميزة"
    "المزيد من السيارات المميزة",
    "سيارات مميزة إضافية",
    "سيارات مميزة أخرى",
    "سيارات مميزة",
    "سيارات مستعملة",
    "المزيد من السيارات المميزة",
    "سيارات مميزة أخرى",
    "More featured cars",
    "Featured cars",
    "Additional featured cars",
    
    
]

# Pull links robustly: anchor hrefs that look like used-car detail pages.

JS_EXTRACT_CARD_LINKS = r"""
(() => {
  const labels = %LABELS%;
  const out = [];
  const seen = new Set();

  const norm = (s) => (s || "").trim();

  for (const label of labels) {
    // Find the section by aria-label (sometimes it’s not a <section>, could be any container)
    const root = document.querySelector(`[aria-label="${label}"]`);
    if (!root) continue;

    // Grab all anchors that point to used-cars details (robust)
    const anchors = root.querySelectorAll('a[href*="/ar/used-cars/"]');

    for (const a of anchors) {
      // IMPORTANT: use a.href (DOM property) not getAttribute
      const href = norm(a.href || "");
      if (!href) continue;

      // Keep only true detail pages
      if (!href.includes("/ar/used-cars/")) continue;

      // Dedup
      const key = href.split("#")[0];
      if (seen.has(key)) continue;
      seen.add(key);

      out.push({
        href: key,                 // now ABSOLUTE URL
        text: norm(a.textContent),
        ariaLabel: norm(a.getAttribute("aria-label") || ""),
        sectionLabel: label,
      });
    }
  }

  return out;
})()
"""

async def wait_dom_ready(tab: Any, timeout_sec: float = 45.0) -> None:
    # simple readiness wait (Next.js hydration)
    end = asyncio.get_event_loop().time() + timeout_sec
    while asyncio.get_event_loop().time() < end:
        try:
            ready = await tab.evaluate("document.readyState")
            if str(ready) in ("interactive", "complete"):
                return
        except Exception:
            pass
        await asyncio.sleep(0.25)

async def scrape_search_page(tab: Any, labels: List[str] = None) -> List[dict]:
    labels = labels or SECTION_ARIA_LABELS

    await wait_dom_ready(tab)
    # light scroll to trigger lazy rendering
    try:
        await tab.evaluate("window.scrollTo(0, 900)")
        await tab.sleep(0.5)
        await tab.evaluate("window.scrollTo(0, 0)")
    except Exception:
        await asyncio.sleep(0.5)

    js = JS_EXTRACT_CARD_LINKS.replace("%LABELS%", __import__("json").dumps(labels, ensure_ascii=False))
    cards = unwrap_remote(await tab.evaluate(js))
    if cards:
        log("search", f"Sample card: {cards[0]}")

    if not isinstance(cards, list):
        cards = []

    log("search", f"Found {len(cards)} card links across labeled sections.")
    return cards
