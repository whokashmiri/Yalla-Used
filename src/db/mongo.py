from __future__ import annotations

import os
from typing import Any, Dict

from pymongo import MongoClient
from pymongo.collection import Collection

from ..utils.log import log

_client: MongoClient | None = None


def get_collection() -> Collection:
    global _client
    uri = os.environ.get("MONGO_URI", "").strip()
    if not uri:
        raise RuntimeError("MONGO_URI is required in .env")

    db_name = os.environ.get("DB_NAME", "projectForever").strip() or "projectForever"
    col_name = (
        os.environ.get("COLLECTION", "yallamotor_used_cards").strip()
        or "yallamotor_used_cards"
    )

    if _client is None:
        log("db", f"Connected uri={uri}")
        log("db", f"Target db={db_name} collection={col_name}")
        _client = MongoClient(uri)

    return _client[db_name][col_name]


def exists_id(ad_id: str | None = None, url: str | None = None) -> bool:
    """
    Check if doc exists by _id (adId preferred, fallback to url).
    """
    col = get_collection()

    _id = (str(ad_id or "").strip() or str(url or "").strip()).strip()
    if not _id:
        return False

    try:
        return col.find_one({"_id": _id}, {"_id": 1}) is not None
    except Exception:
        return False


def upsert_doc(doc: Dict[str, Any]) -> None:
    col = get_collection()

    url = str(doc.get("url") or "").strip()
    ad_id = str(doc.get("adId") or "").strip()
    _id = ad_id or url

    if not _id:
        log("db", "SKIP: missing both adId and url")
        return

    res = col.update_one({"_id": _id}, {"$set": {**doc, "_id": _id}}, upsert=True)

    try:
        cnt = col.count_documents({})
    except Exception:
        cnt = -1

    log(
        "db",
        f"UPSERT OK _id={_id} matched={res.matched_count} modified={res.modified_count} upserted={res.upserted_id} totalDocs={cnt}",
    )
