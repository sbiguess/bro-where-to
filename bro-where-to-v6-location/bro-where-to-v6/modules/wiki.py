"""Short English Wikipedia summary and photo for famous landmarks (free, no key)."""
from functools import lru_cache
from urllib.parse import quote

import requests

HEADERS = {"User-Agent": "BroWhereTo/2.0 (student travel planner)"}


def _title_from_wikidata(wikidata_id):
    response = requests.get(
        "https://www.wikidata.org/w/api.php",
        params={"action": "wbgetentities", "ids": wikidata_id, "props": "sitelinks",
                "sitefilter": "enwiki", "format": "json"},
        headers=HEADERS, timeout=8,
    )
    response.raise_for_status()
    entity = response.json().get("entities", {}).get(wikidata_id, {})
    return entity.get("sitelinks", {}).get("enwiki", {}).get("title")


@lru_cache(maxsize=256)
def get_landmark_info(wikidata=None, wikipedia=None):
    """-> {'title', 'summary', 'image', 'url'} or None when nothing is found / offline."""
    try:
        title = None
        if wikipedia and wikipedia.lower().startswith("en:"):
            title = wikipedia[3:]
        elif wikidata:
            title = _title_from_wikidata(wikidata)
        if not title:
            return None
        response = requests.get(
            "https://en.wikipedia.org/api/rest_v1/page/summary/" + quote(title.replace(" ", "_"), safe=""),
            headers=HEADERS, timeout=8,
        )
        response.raise_for_status()
        data = response.json()
        if not data.get("extract"):
            return None
        return {
            "title": data.get("title", title),
            "summary": data["extract"],
            "image": (data.get("thumbnail") or {}).get("source"),
            "url": (data.get("content_urls", {}).get("desktop") or {}).get("page"),
        }
    except (requests.RequestException, ValueError, KeyError):
        return None
