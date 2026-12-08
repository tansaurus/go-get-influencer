"""Free (no-AI) metrics and filters. These run before any paid AI call."""
from __future__ import annotations

import re
import statistics
from datetime import datetime, timezone

TIERS = [  # (upper bound exclusive, name)
    (10_000, "나노"),
    (100_000, "마이크로"),
    (1_000_000, "매크로"),
    (float("inf"), "메가"),
]

SPONSOR_PATTERNS = [
    r"#ad\b", r"#sponsored", r"\bsponsored\b", r"paid promotion", r"#pr\b",
    r"유료\s*광고", r"#광고", r"협찬", r"제품\s*제공", r"提供", r"タイアップ", r"#PR",
]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def tier(subscribers: int | None) -> str:
    if subscribers is None:
        return "비공개"
    for bound, name in TIERS:
        if subscribers < bound:
            return name
    return "메가"


def _parse_ts(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def days_since(ts: str, now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    return (now - _parse_ts(ts)).total_seconds() / 86400


def engagement_rate(videos: list[dict]) -> float:
    """Median of (likes + comments) / views over recent videos."""
    rates = [(v["likes"] + v["comments"]) / v["views"] for v in videos if v["views"] > 0]
    return statistics.median(rates) if rates else 0.0


def view_trend_ratio(videos: list[dict]) -> float | None:
    """Median views of the newer half / older half (videos sorted newest first).

    Videos younger than 3 days are skipped: their view counts are still climbing.
    """
    settled = [v for v in videos if days_since(v["published_at"]) >= 3]
    if len(settled) < 4:
        return None
    half = len(settled) // 2
    newer = statistics.median(v["views"] for v in settled[:half])
    older = statistics.median(v["views"] for v in settled[half:])
    return newer / older if older else None


def subscriber_growth(history: list[list]) -> float | None:
    """Relative change between the oldest and newest stored [date, subs] points."""
    pts = [p for p in history if p[1] is not None]
    if len(pts) < 2 or not pts[0][1]:
        return None
    return (pts[-1][1] - pts[0][1]) / pts[0][1]


def trend_label(view_ratio: float | None, sub_growth: float | None) -> str:
    signals = []
    if view_ratio is not None:
        signals.append(1 if view_ratio >= 1.2 else -1 if view_ratio <= 0.8 else 0)
    if sub_growth is not None:
        signals.append(1 if sub_growth >= 0.03 else -1 if sub_growth < 0 else 0)
    if not signals:
        return "판단 불가"
    score = sum(signals)
    return "상승" if score > 0 else "하락" if score < 0 else "정체"


def sponsored_ratio(videos: list[dict]) -> float:
    if not videos:
        return 0.0
    pat = re.compile("|".join(SPONSOR_PATTERNS), re.IGNORECASE)
    hits = sum(1 for v in videos if pat.search(v["title"] + "\n" + v["description"]))
    return hits / len(videos)


def disclosure_hits(text: str) -> list[str]:
    """Ad/sponsorship disclosure phrases found in the text (e.g. '#광고', '제품 제공')."""
    hits = []
    for p in SPONSOR_PATTERNS:
        m = re.search(p, text or "", re.IGNORECASE)
        if m and m.group(0) not in hits:
            hits.append(m.group(0))
    return hits


def matched_terms(video: dict, terms: list[str]) -> list[str]:
    """Brand terms that appear in the title, description or tags (case-insensitive)."""
    text = (video["title"] + "\n" + video["description"] + "\n" + " ".join(video.get("tags", []))).lower()
    return [t for t in terms if t.lower() in text]


def public_emails(text: str) -> list[str]:
    """Emails the creator published in their own channel description."""
    return sorted(set(EMAIL_RE.findall(text or "")))


def beauty_ratio(videos: list[dict], keywords: list[str]) -> float:
    if not videos:
        return 0.0
    kws = [k.lower() for k in keywords]
    hits = 0
    for v in videos:
        text = (v["title"] + " " + v["description"] + " " + " ".join(v.get("tags", []))).lower()
        if any(k in text for k in kws):
            hits += 1
    return hits / len(videos)


# ---- filters: return a reason string when rejected, None when kept ----------

def prefilter_channel(ch: dict, seen: set[str], cfg: dict) -> str | None:
    if ch["id"] in seen:
        return "이미 검토함"
    subs = ch["subscribers"]
    if subs is None:
        return "구독자 수 비공개"
    if subs < cfg["min_subscribers"] or subs > cfg["max_subscribers"]:
        return "구독자 범위 밖"
    return None


def postfilter_videos(videos: list[dict], cfg: dict) -> str | None:
    if len(videos) < cfg["min_recent_videos"]:
        return "최근 영상 부족"
    if days_since(videos[0]["published_at"]) > cfg["max_days_since_upload"]:
        return "최근 업로드 없음"
    if beauty_ratio(videos, cfg["beauty_keywords"]) < cfg["min_beauty_ratio"]:
        return "뷰티 콘텐츠 비중 낮음"
    if engagement_rate(videos) < cfg["min_engagement_rate"]:
        return "참여율 미달"
    return None
