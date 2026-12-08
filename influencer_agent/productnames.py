"""Name mentioned products the way our own product table (products.yaml) does.

The AI reads product names off video titles, so the same item shows up in Korean, English or
Japanese. Everything that is shown or counted goes through here:
  - a product in our table      -> "<brand> <Korean name from products.yaml>"
  - one of ours, not in table   -> "<brand> · 목록 외 제품"  (original wording kept for the detail view)
  - brand not recognised        -> "기타 · 목록 외 제품"
"""
from __future__ import annotations

import re

OTHER = "목록 외 제품"

# brand -> spellings seen in titles (Korean, English, Japanese). Matched case/space-insensitively.
BRAND_ALIASES = {
    "밀크터치": ["밀크터치", "milktouch", "milk touch", "ミルクタッチ"],
    "성분에디터": ["성분에디터", "sungboon editor", "sungbooneditor", "sungboon", "ソンブンエディター"],
    "마미케어": ["마미케어", "mommycare", "mommy care", "マミーケア"],
}


def _norm(s: str) -> str:
    return re.sub(r"[\s\-_·.,()\[\]/&+'\"]+", "", (s or "").lower())


def brand_of(text: str) -> str | None:
    t = _norm(text)
    for brand, aliases in BRAND_ALIASES.items():
        if any(_norm(a) in t for a in aliases):
            return brand
    return None


def match_catalog(text: str, products: dict[str, dict]) -> str | None:
    """Our product id if the free-text name clearly is one of ours (Korean or English name inside it)."""
    t = _norm(text)
    best, best_len = None, 0
    for pid, p in products.items():
        for name in (p.get("name"), p.get("name_en")):
            n = _norm(name or "")
            if len(n) >= 6 and n in t and len(n) > best_len:
                best, best_len = pid, len(n)
    return best


def catalog_name(pid: str, products: dict[str, dict]) -> str:
    p = products.get(pid)
    return f"{p['brand']} {p['name']}" if p else pid


def mention_brand(mention: dict) -> str | None:
    """The one brand a video was found by, if exactly one (used when a product name lacks the brand)."""
    brands = {b for t in mention.get("matched_terms", []) if (b := brand_of(t))}
    return brands.pop() if len(brands) == 1 else None


def mention_products(ai: dict | None, products: dict[str, dict],
                     default_brand: str | None = None) -> tuple[list[str], list[str]]:
    """(names for display/counting in our table's terms, original wording of items not in the table)."""
    if not ai:
        return [], []
    ids = [p for p in ai.get("product_ids", []) if p in products]
    names, originals = [], []
    for raw in ai.get("other_products", []):
        pid = match_catalog(raw, products)
        if pid:
            ids.append(pid)
            continue
        originals.append(raw)
        names.append(f"{brand_of(raw) or default_brand or '기타'} · {OTHER}")
    out = [catalog_name(p, products) for p in dict.fromkeys(ids)]
    return out + list(dict.fromkeys(names)), originals
