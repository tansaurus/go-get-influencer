"""Copy found influencers and brand mentions into the team's Google Sheet after each run.

The sheet is a read-only *view* for marketers: state.json stays the source of truth, and each sync
rewrites the two tabs below in full. Review status/memo columns are read from the dashboard's
review tabs, so marketers see them side by side.

Needs (GitHub Secrets -> env):
  GCP_SERVICE_ACCOUNT_JSON  the service-account key JSON (whole file contents)
  REVIEW_SHEET              the sheet URL or key (same sheet the dashboard uses)
Without them, syncing is skipped.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import productnames as pn
from . import textfmt as tf

INFLUENCER_TAB = "인플루언서 목록"
MENTION_TAB = "브랜드 언급 목록"


def credentials() -> tuple[dict | None, str | None]:
    raw = os.environ.get("GCP_SERVICE_ACCOUNT_JSON")
    key_file = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE")
    info = json.loads(raw) if raw else json.loads(Path(key_file).read_text(encoding="utf-8")) if key_file else None
    return info, os.environ.get("REVIEW_SHEET")


def _reviews(sh, tab: str) -> dict[str, list[str]]:
    """key -> [status, memo, updated_by, updated_at, products] from the dashboard's review tab, if it
    exists (products: hand-entered product names, mention tab only)."""
    import gspread
    try:
        rows = sh.worksheet(tab).get_all_values()
    except gspread.exceptions.WorksheetNotFound:
        return {}
    return {r[0]: (r[2:7] + [""] * 5)[:5] for r in rows[1:] if r and r[0]}


def influencer_rows(state: dict, products: dict, reviews: dict) -> list[list]:
    header = ["분석일", "채널", "채널 링크", "국가", "규모", "구독자", "추세", "참여율(%)", "협찬 표시 비율(%)",
              "분위기", "사람 확인 필요", "키워드", "시청자 고민", "최근 리뷰 제품", "추천 제품", "추천 이유",
              "적합도", "공개 이메일", "자발적 언급 영상 수", "메일 제목", "메일 초안",
              "검토 상태", "메모", "수정자", "수정일", "channel_id"]
    rows = [header]
    recs = sorted(state.get("influencers", {}).values(), key=lambda r: r.get("analyzed_at") or "", reverse=True)
    for r in recs:
        m = r.get("match", {})
        picks = m.get("picks", [])
        rv = reviews.get(r["id"], ["신규", "", "", "", ""])
        confirmed = rv[4].strip() if len(rv) > 4 else ""  # vibe a marketer confirmed: wins, flag cleared
        rows.append([
            (r.get("analyzed_at") or "")[:10], r["title"], f"https://www.youtube.com/channel/{r['id']}",
            r.get("country") or "", r.get("tier", ""), r.get("subscribers") or "", r.get("trend", ""),
            round(r.get("engagement_rate", 0) * 100, 1), round(r.get("sponsored_ratio", 0) * 100),
            confirmed or r.get("vibe_label", ""), "예" if r.get("needs_review") and not confirmed else "",
            ", ".join(r.get("keywords", [])), ", ".join(r.get("audience_concerns", [])),
            ", ".join(f"{p['brand']} {p['product']}" + (" (협찬)" if p.get("sponsored") else "")
                      for p in r.get("reviewed_products", [])),
            ", ".join(products.get(p["product_id"], {}).get("name", p["product_id"]) for p in picks),
            "\n".join(f"[{products.get(p['product_id'], {}).get('name', p['product_id'])}]\n"
                      + tf.md(tf.pick_reasons(p), "• ") for p in picks),
            "\n".join([tf.fit(m)[0]] + ["• " + c for c in tf.fit(m)[1]]),
            ", ".join(r.get("public_emails", [])), r.get("organic_mentions", 0) or "",
            m.get("email", {}).get("subject", ""), m.get("email", {}).get("body", ""),
            rv[0] or "신규", rv[1], rv[2], rv[3], r["id"],
        ])
    return rows


def mention_rows(state: dict, products: dict, reviews: dict) -> list[list]:
    header = ["게시일", "영상", "영상 링크", "채널", "규모", "구독자", "조회수", "협찬 구분", "협찬 근거",
              "태도", "언급 방식", "언급된 제품", "제품표에 없는 제품 (영상 속 표기)", "AI 요약", "시청자 반응", "찾은 날",
              "대응 상태", "메모", "수정자", "수정일", "video_id", "channel_id"]
    rows = [header]
    recs = sorted(state.get("mentions", {}).values(), key=lambda m: m.get("published_at") or "", reverse=True)
    for m in recs:
        ai = m.get("ai") or {}
        prods, originals = pn.mention_products(ai, products, pn.mention_brand(m))
        rv = reviews.get(m["video_id"], ["신규", "", "", "", ""])
        if len(rv) > 4 and rv[4].strip():  # a marketer entered the products by hand: that wins
            prods = [p.strip() for p in rv[4].split(",") if p.strip()]
        rows.append([
            (m.get("published_at") or "")[:10], m["title"], m["url"], m["channel"], m.get("tier", ""),
            m.get("subscribers") if m.get("subscribers") is not None else "", m.get("views", 0),
            m["sponsorship"], ", ".join(m.get("disclosure", [])),
            ai.get("sentiment", "AI 확인 안 함"), ai.get("mention_type", ""), ", ".join(prods), ", ".join(originals),
            tf.md(tf.mention_points(ai), "• "), ai.get("audience_reaction", ""), (m.get("found_at") or "")[:10],
            rv[0] or "신규", rv[1], rv[2], rv[3], m["video_id"], m["channel_id"],
        ])
    return rows


def _write(sh, title: str, rows: list[list]) -> None:
    import gspread
    try:
        ws = sh.worksheet(title)
    except gspread.exceptions.WorksheetNotFound:
        ws = sh.add_worksheet(title=title, rows=len(rows) + 10, cols=len(rows[0]))
    ws.clear()
    ws.resize(rows=max(len(rows), 2), cols=len(rows[0]))  # values.update does not grow the grid
    ws.update(rows, "A1", raw=True)  # raw: text such as '=...' is never run as a formula
    ws.freeze(rows=1)


def sync(state: dict, products_list: list[dict], which: tuple[str, ...] = ("influencers", "mentions")) -> str:
    """Returns a short status for logs/stats: 'skipped (...)', 'ok' or raises on failure."""
    info, sheet = credentials()
    if not info or not sheet:
        return "skipped (GCP_SERVICE_ACCOUNT_JSON / REVIEW_SHEET not set)"
    import gspread

    from review_store import MENTION_TAB as MENTION_REVIEW_TAB, TAB as REVIEW_TAB
    products = {p["id"]: p for p in products_list}
    gc = gspread.service_account_from_dict(info)
    sh = gc.open_by_url(sheet) if sheet.startswith("http") else gc.open_by_key(sheet)
    if "influencers" in which:
        _write(sh, INFLUENCER_TAB, influencer_rows(state, products, _reviews(sh, REVIEW_TAB)))
    if "mentions" in which:
        _write(sh, MENTION_TAB, mention_rows(state, products, _reviews(sh, MENTION_REVIEW_TAB)))
    return "ok"
