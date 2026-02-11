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



JS_SCROLL_TO_FEATURES = r"""
(() => {
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();

  const panel = document.querySelector("#features-panel");
  if (!panel) return { ok:false, reason:"no_panel" };

  try { panel.scrollIntoView({block:"center", inline:"center"}); } catch(e) {}
  return { ok:true };
})()
"""


JS_EXPAND_FEATURES = r"""
(() => {
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();

  const panel = document.querySelector("#features-panel");
  if (!panel) return { clicked:false, reason:"no_panel" };

  // best: aria-label="الميزات"
  let btn = panel.querySelector('button[aria-label="الميزات"]');

  // fallback: any button containing "عرض المزيد"
  if (!btn) {
    btn = Array.from(panel.querySelectorAll("button")).find(b => {
      const t = norm(b.innerText);
      return t.includes("عرض المزيد");
    }) || null;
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


# ✅ return JSON STRING to avoid nodriver unwrap issues
JS_READ_FEATURES_JSON = r"""
(() => {
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
  const panel = document.querySelector("#features-panel");
  if (!panel) return JSON.stringify([]);

  const spans = Array.from(panel.querySelectorAll("span.text-base.capitalize[title]"));
  const out = [];
  const seen = new Set();

  for (const s of spans) {
    const t = norm(s.getAttribute("title") || s.textContent || "");
    if (!t) continue;
    if (seen.has(t)) continue;
    seen.add(t);
    out.push(t);
  }

  return JSON.stringify(out);
})()
"""


JS_READ_SEO_DESCRIPTION_HTML = r"""
(() => {
  const el = document.querySelector("div.seo-section");
  if (!el) return "";
  return (el.innerHTML || "").trim(); // keep <br>
})()
"""



JS_READ_PRICE_COMPARISON_JSON = r"""
(() => {
  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();

  // 1) Find the H2 that says "مقارنة السعر"
  const h2s = Array.from(document.querySelectorAll("h2"));
  const h2 =
    h2s.find(x => clean(x.textContent) === "مقارنة السعر") ||
    h2s.find(x => clean(x.textContent).includes("مقارنة السعر")) ||
    null;

  if (!h2) {
    return JSON.stringify({
      ok: false,
      reason: "no_h2",
      marketMinText: "",
      marketMaxText: "",
      markerPriceText: "",
      marketMin: null,
      marketMax: null,
      markerPrice: null
    });
  }

  // 2) Container: nearest card-like block (walk up)
  let root = h2.closest("div.rounded-lg") || h2.parentElement;
  if (!root) root = document.body;

  // 3) Min/Max: look for the "justify-between" row under this block
  // We accept any div that has 2 spans containing "ريال"
  const rows = Array.from(root.querySelectorAll("div"));
  let minMaxRow = null;

  for (const r of rows) {
    const spans = Array.from(r.querySelectorAll("span"));
    if (spans.length < 2) continue;
    const t0 = clean(spans[0].textContent);
    const t1 = clean(spans[1].textContent);
    if (t0.includes("ريال") && t1.includes("ريال") && /\d/.test(t0) && /\d/.test(t1)) {
      // prefer rows that look like the header row (often justify-between)
      const cls = (r.className || "").toString();
      if (cls.includes("justify-between")) { minMaxRow = r; break; }
      if (!minMaxRow) minMaxRow = r;
    }
  }

  const spans = minMaxRow ? Array.from(minMaxRow.querySelectorAll("span")) : [];
  const marketMinText = clean(spans[0]?.textContent || "");
  const marketMaxText = clean(spans[1]?.textContent || "");

  // 4) Marker: the tooltip pill (blue). We find the closest "text-white" pill containing ريال+digits
  const markerEl =
    Array.from(root.querySelectorAll("div"))
      .find(d => {
        const cls = (d.className || "").toString();
        const t = clean(d.textContent);
        return cls.includes("text-white") && t.includes("ريال") && /\d/.test(t) && t.length <= 30;
      }) || null;

  const markerPriceText = clean(markerEl?.textContent || "");

  const toNumber = (t) => {
    const n = (t || "").replace(/[^\d]/g, "");
    if (!n) return null;
    const v = Number(n);
    return Number.isFinite(v) ? v : null;
  };

  const out = {
    ok: Boolean(marketMinText || marketMaxText || markerPriceText),
    reason: "ok",
    marketMinText,
    marketMaxText,
    markerPriceText,
    marketMin: toNumber(marketMinText),
    marketMax: toNumber(marketMaxText),
    markerPrice: toNumber(markerPriceText)
  };

  if (!out.ok) out.reason = "not_found_inside_root";
  return JSON.stringify(out);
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
        # -----------------------------
    # Features
    # -----------------------------
    features: Dict[str] = []
    try:
        _ = unwrap_remote(await tab.evaluate(JS_SCROLL_TO_FEATURES))
        await asyncio.sleep(0.6)

        # count before
        before_raw = unwrap_remote(
            await tab.evaluate("""(() => {
              const p = document.querySelector("#features-panel");
              if (!p) return 0;
              return p.querySelectorAll("span.text-base.capitalize[title]").length;
            })()""")
        )
        try:
            before_count = int(before_raw or 0)
        except Exception:
            before_count = 0

        # click expand a few times (some pages keep the same button but expand list)
        for _attempt in range(3):
            click_res = unwrap_remote(await tab.evaluate(JS_EXPAND_FEATURES))
            await asyncio.sleep(0.9)

            raw = unwrap_remote(await tab.evaluate(JS_READ_FEATURES_JSON))
            if not isinstance(raw, str):
                raw = str(raw or "")

            arr = json.loads(raw) if raw.strip() else []
            if isinstance(arr, list) and len(arr) >= max(8, before_count):
                features = [str(x).strip() for x in arr if str(x).strip()]
                break

            # small nudge down (sometimes expansion loads below fold)
            try:
                await tab.evaluate("window.scrollBy(0, 250)")
            except Exception:
                pass
            await asyncio.sleep(0.6)

        if features:
            log("features", f"✓ Extracted {len(features)} features")
        else:
            log("features", "No features extracted")
    except Exception as e:
        log("features", f"FAILED: {e}")
        features = []


    # -----------------------------
    # Price comparison (مقارنة السعر)
    # -----------------------------
    price_comparison = {
        "ok": False,
        "marketMinText": "",
        "marketMaxText": "",
        "markerPriceText": "",
        "marketMin": None,
        "marketMax": None,
        "markerPrice": None,
    }

    try:
        raw = unwrap_remote(await tab.evaluate(JS_READ_PRICE_COMPARISON_JSON))
        if not isinstance(raw, str):
            raw = str(raw or "")
        parsed = json.loads(raw) if raw.strip() else {}
        if isinstance(parsed, dict):
            price_comparison.update(parsed)
            if price_comparison.get("ok"):
                log(
                    "price_compare",
                    f"✓ min={price_comparison.get('marketMin')} max={price_comparison.get('marketMax')} marker={price_comparison.get('markerPrice')}",
                )
    except Exception as e:
        log("price_compare", f"FAILED: {e}")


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
        "features": features,
        "priceComparison": price_comparison,
        "description": seo_description_html,
        "scrapedAt": datetime.now(timezone.utc).isoformat(),
    }

    imgs_count = len(doc.get("images") or [])
    highlights_count = len(doc.get("highlights") or {})
    features_count = len(doc.get("features") or [])
    log("detail", f"... highlights={highlights_count} features={features_count}")


    log(
        "detail",
        f"adId={doc['adId'] or 'N/A'} imgs={imgs_count} phone={'yes' if doc.get('phone') else 'no'} highlights={highlights_count}",
    )
    return doc
