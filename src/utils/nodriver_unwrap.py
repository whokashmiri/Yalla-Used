from __future__ import annotations
from typing import Any

def _pairs_to_dict_if_possible(items: list) -> Any:
    """
    Convert [['k', v], ['k2', v2]] into {'k': v, 'k2': v2}
    Only when it clearly looks like key/value pairs.
    """
    if not items:
        return items

    ok = True
    for it in items:
        if not isinstance(it, (list, tuple)) or len(it) != 2 or not isinstance(it[0], str):
            ok = False
            break
    if not ok:
        return items

    out = {}
    for k, v in items:
        out[k] = v
    return out

def unwrap_remote(obj: Any) -> Any:
    """
    nodriver sometimes returns values as RemoteObjects:
      {"type": "...", "value": ...}
    and sometimes maps as list-of-pairs:
      [["href","..."],["text","..."]]
    This function recursively unwraps into plain Python types.
    """
    # RemoteObject wrapper
    if isinstance(obj, dict) and "type" in obj and "value" in obj and len(obj) <= 4:
        return unwrap_remote(obj.get("value"))

    if isinstance(obj, dict):
        return {k: unwrap_remote(v) for k, v in obj.items()}

    if isinstance(obj, list):
        # unwrap first
        unwrapped_list = [unwrap_remote(x) for x in obj]
        # then convert list-of-pairs -> dict if it matches pattern
        maybe_dict = _pairs_to_dict_if_possible(unwrapped_list)
        return maybe_dict

    return obj
