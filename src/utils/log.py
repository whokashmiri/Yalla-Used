from __future__ import annotations

import datetime as _dt

def log(tag: str, msg: str) -> None:
    ts = _dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] [{tag}] {msg}")
