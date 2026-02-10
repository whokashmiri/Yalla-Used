from __future__ import annotations

from urllib.parse import urljoin

BASE = "https://ksa.yallamotor.com"

def abs_url(href: str) -> str:
    if not href:
        return ""
    return href if href.startswith("http") else urljoin(BASE, href)
