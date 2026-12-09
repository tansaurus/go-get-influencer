"""Name mentioned products the way our own product table (products.yaml) does.

The AI reads product names off video titles, so the same item shows up in Korean, English or
Japanese ("Green Tomato NMN Pore Ampoule", "그린토마토 NMN 모공 앰플", "グリーントマト ..."). Every
name is turned into Korean word units through WORDS and compared word by word with our names.
Everything that is shown or counted goes through here:
  - a product in our table        -> "<brand> <Korean name from products.yaml>"
  - a known product not in table  -> "<brand> <Korean name from OFF_CATALOG> (목록 외)"
  - one of ours, not recognised   -> "<brand> · 목록 외 제품"  (original wording kept for the detail view)
  - brand not recognised          -> "기타 · 목록 외 제품"
"""
from __future__ import annotations

import math
import re

OTHER = "목록 외 제품"

# brand -> spellings seen in titles (Korean, English, Japanese). Matched case/space-insensitively.
BRAND_ALIASES = {
    "밀크터치": ["밀크터치", "milktouch", "milk touch", "ミルクタッチ"],
    "성분에디터": ["성분에디터", "sungboon editor", "sungbooneditor", "sungboon", "sbedt", "ソンブンエディター"],
    "마미케어": ["마미케어", "mommycare", "mommy care", "マミーケア"],
}

# One line per word: the Korean word used in products.yaml first, then the spellings that mean the
# same thing in English / Japanese / other Korean wording. Add a line when a new name does not match.
WORDS = """
앰플 ampoule ampule アンプル
토너 toner トナー 化粧水
패드 pad パッド
크림 cream クリーム
세럼 serum セラム 美容液
선크림 sunscreen suncream sunblock 日焼け止め 선케어
마스크 mask マスク 마스크팩
쿠션 cushion クッション
틴트 tint ティント
글로스 gloss グロス
립 lip リップ
타투 tattoo タトゥー
블랙 black 黒 ブラック
실버 silver シルバー
실크 silk シルク
펩타이드 peptide ペプチド
콜라겐 collagen コラーゲン
딥 deep ディープ
리프팅 lifting リフティング
그린토마토 greentomato グリーントマト
포어 pore 모공 毛穴 ポア
하이드로 hydro
수딩 soothing 진정
필링 peeling ピーリング
점보 jumbo
볼륨 volume ボリューム
하트핏 heartfit
데일리 daily デイリー
코직산 kojic コウジ酸
나이아신아마이드 niacinamide ナイアシンアミド
브라이트닝 brightening ブライトニング
핑크 pink ピンク
비타민 vitamin ビタミン
글로우 glow グロウ
부스팅 boosting
블루아가베 blueagave
히알이온 hyalion
수분 moisture hydrating
레티날 retinal レチナール
레티놀 retinol レチノール
부스트업 boostup
레드어성초 redhouttuynia houttuynia 어성초
릴리프 relief
듀얼 dual デュアル
레이어 layer
커버 cover カバー
글레이징 glazing
글레이즈드 glazed
스킨 skin スキン
키트 kit キット
오버나잇 overnight
4데이즈 4days
필러 filler フィラー
하이드로겔 hydrogel
아이패치 eyepatch アイパッチ
스테인 stain
쉬어 sheer
베일 veil
티슈 tissue
젤리 jelly ゼリー ジェリー
틴티드 tinted ティンティッド
러브포션 lovepotion ラブポーション
샤인 shine シャイン
오너먼트 ornament
프리즘 prism
펄 pearl パール
바쿠치올 bakuchiol
블러 blur
프라이머 primer プライマー
글루타치온 glutathione
오로라 aurora
일루미네이팅 illuminating
올데이 allday
코렉팅 correcting
베이스 base
듀이 dewy デューイ
글래스 glass グラス
파운데이션 foundation ファンデーション
블러쉬 blush blusher チーク
아이브로우 eyebrow アイブロウ
티트리 teatree
트러블 trouble
히알루론 hyaluron
산삼 wildginseng
골드 gold ゴールド
미스트 mist ミスト
아티스트 artist
시크릿 secret
프렙 prep
스킨팩 skinpack
바다포도 seagrape
클렌저 cleanser クレンジング
바디워시 bodywash
바디크림 bodycream
로션 lotion ローション
톤업 toneup
"""

# Products of our brands that videos mention often but that are not in products.yaml (so they are
# never recommended). Listing them here lets every spelling count as one product.
OFF_CATALOG = [
    {"brand": "성분에디터", "name": "실크 펩타이드 EGF 토너"},
    {"brand": "성분에디터", "name": "EGF 글레이징 토너"},
    {"brand": "성분에디터", "name": "딥 콜라겐 실크 펩타이드 앰플"},
    {"brand": "성분에디터", "name": "딥 콜라겐 크림 인 세럼"},
    {"brand": "성분에디터", "name": "필러 세럼"},
    {"brand": "성분에디터", "name": "글레이즈드 스킨 콜라겐 마스크 키트"},
    {"brand": "성분에디터", "name": "4데이즈 오버나잇 마스크"},
]

MATCH_RATIO = 0.8   # share of the product's words that must appear in the mentioned name
STOPWORDS = {"인", "in", "the", "and", "앤드"}


def _norm(s: str) -> str:
    return re.sub(r"[\s\-_·.,()\[\]/&+'\"%:]+", "", (s or "").lower())


def _build_words() -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for line in WORDS.strip().splitlines():
        parts = [_norm(w) for w in line.split()]
        for w in parts:
            groups[w] = parts
    return groups


_WORDS = _build_words()


def _segment(token: str) -> list[str]:
    """Split a Korean compound such as '실크펩타이드' or '모공앰플' into words WORDS knows."""
    if token in _WORDS or len(token) < 3:
        return [token]
    for i in range(len(token) - 1, 0, -1):
        head, tail = token[:i], token[i:]
        if head in _WORDS:
            rest = _segment(tail)
            if all(r in _WORDS for r in rest):
                return [head] + rest
    return [token]


def _words(name: str) -> list[list[str]]:
    """The product name as a list of words, each with every spelling that counts as that word."""
    out = []
    for raw in (name or "").split():
        token = _norm(raw)
        if not token or token in STOPWORDS:
            continue
        for t in _segment(token):
            out.append(_WORDS.get(t, [t]))
    return out


def _score(text_norm: str, name: str) -> float:
    words = _words(name)
    if not words:
        return 0.0
    hits = [any(v in text_norm for v in variants) for variants in words]
    # the last word is the product type (앰플, 토너, 틴트 ...): an ampoule is never a toner
    if not hits[-1]:
        return 0.0
    n_hit = sum(hits)
    if n_hit < min(3, len(words)) or n_hit < math.ceil(MATCH_RATIO * len(words)):
        return 0.0
    return n_hit / len(words)


def brand_of(text: str) -> str | None:
    t = _norm(text)
    for brand, aliases in BRAND_ALIASES.items():
        if any(_norm(a) in t for a in aliases):
            return brand
    return None


def _best(text: str, candidates: list[tuple[str, dict]], brand: str | None) -> tuple[str | None, float]:
    t = _norm(text)
    best, best_score = None, 0.0
    for key, p in candidates:
        if brand and p.get("brand") != brand:
            continue
        for name in (p.get("name"), p.get("name_en")):
            s = _score(t, name or "")
            if s > best_score:
                best, best_score = key, s
    return best, best_score


def match_catalog(text: str, products: dict[str, dict], brand: str | None = None) -> str | None:
    """Our product id if the free-text name (any language) clearly is one of ours."""
    return _best(text, list(products.items()), brand_of(text) or brand)[0]


def match_off_catalog(text: str, brand: str | None = None) -> str | None:
    """Display name of a known product that is ours but not in products.yaml."""
    cands = [(f"{p['brand']} {p['name']} (목록 외)", p) for p in OFF_CATALOG]
    return _best(text, cands, brand_of(text) or brand)[0]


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
        pid = match_catalog(raw, products, default_brand)
        if pid:
            ids.append(pid)
            continue
        originals.append(raw)
        names.append(match_off_catalog(raw, default_brand)
                     or f"{brand_of(raw) or default_brand or '기타'} · {OTHER}")
    out = [catalog_name(p, products) for p in dict.fromkeys(ids)]
    return out + list(dict.fromkeys(names)), originals
