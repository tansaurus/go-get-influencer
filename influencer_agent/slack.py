"""Slack Incoming Webhook reporting. With dry_run, messages are printed instead."""
from __future__ import annotations

import json

import requests

from . import textfmt as tf


def _trunc(text: str, n: int = 2900) -> str:  # Slack section text limit is 3000
    return text if len(text) <= n else text[: n - 1] + "…"


class Slack:
    def __init__(self, webhook_url: str | None, dry_run: bool = False):
        self.webhook_url = webhook_url
        self.dry_run = dry_run or not webhook_url

    def post(self, text: str, blocks: list[dict] | None = None) -> None:
        payload = {"text": text}
        if blocks:
            payload["blocks"] = blocks[:50]  # Slack limit
        if self.dry_run:
            print("---- [Slack dry-run] ----")
            print(json.dumps(payload, ensure_ascii=False, indent=1))
            return
        resp = requests.post(self.webhook_url, json=payload, timeout=30)
        resp.raise_for_status()

    # ---- message builders ----------------------------------------------
    def new_candidates(self, records: list[dict], stats: dict, products_by_id: dict) -> None:
        for i, r in enumerate(records):
            header = f"🆕 신규 인플루언서 후보 {i + 1}/{len(records)}: {r['title']}"
            picks = "\n".join(
                f"• *{products_by_id.get(p['product_id'], {}).get('name', p['product_id'])}*\n"
                + tf.md(tf.pick_reasons(p), "     ◦ ")
                for p in r["match"]["picks"]
            ) or "• 적합한 제품 없음"
            verdict, cautions = tf.fit(r["match"])
            products = ", ".join(f"{p['brand']} {p['product']}" + (" (협찬)" if p["sponsored"] else "")
                                 for p in r["reviewed_products"][:6]) or "확인된 제품 없음"
            contact = ", ".join(r["public_emails"]) or "채널 소개에 공개 이메일 없음 → 담당자 확인 필요"
            vibe_conf = f" (확신도 {r['vibe_confidence']:.0%})" if r.get("vibe_confidence") is not None else ""
            review_flag = "  ⚠️ 사람 확인 필요" if r.get("needs_review") else ""
            blocks = [
                {"type": "header", "text": {"type": "plain_text", "text": _trunc(header, 150)}},
                {"type": "section", "text": {"type": "mrkdwn", "text": _trunc(
                    f"<https://www.youtube.com/channel/{r['id']}|채널 열기>  ·  {r['tier']} "
                    f"({r['subscribers']:,}명)  ·  추세 *{r['trend']}*  ·  참여율 {r['engagement_rate']:.1%}\n"
                    f"*분위기:* {r['vibe_label']}{vibe_conf}{review_flag}\n{tf.md(tf.vibe_points(r), '• ')}\n"
                    f"*키워드:* {' '.join('#' + k for k in r.get('keywords', []))}\n"
                    f"*시청자 반응*\n{tf.md(tf.audience_points(r), '• ')}\n"
                    f"*최근 리뷰 제품:* {products}\n"
                    f"*협찬 표시 비율:* {r['sponsored_ratio']:.0%}  ·  *연락처:* {contact}"
                )}},
                {"type": "section", "text": {"type": "mrkdwn", "text": _trunc(
                    f"*추천 제품*\n{picks}\n*적합도:* {verdict}"
                    + ("\n" + tf.md(cautions, "⚠️ ") if cautions else ""))}},
                {"type": "section", "text": {"type": "mrkdwn", "text": _trunc(
                    f"*제안 메일 초안 ({r['match']['email']['language']})* — 검토 후 직접 발송하세요\n"
                    f"*제목:* {r['match']['email']['subject']}\n```{r['match']['email']['body']}```")}},
                {"type": "divider"},
            ]
            self.post(header, blocks)
        self.post(f"오늘 실행 요약: {format_stats(stats)}")

    def no_candidates(self, date: str, stats: dict) -> None:
        self.post(f"📭 [{date}] 오늘은 신규 인플루언서 후보를 찾지 못했습니다.\n{format_stats(stats)}")

    def failure(self, date: str, detail: str) -> None:
        self.post(f"🚨 [{date}] 인플루언서 탐색이 정상적으로 끝나지 않았습니다.\n원인: {detail}\n"
                  "후보가 없는 것이 아니라 실행 문제이니 확인이 필요합니다.")


    # ---- brand mentions ---------------------------------------------------
    def new_mentions(self, records: list[dict], stats: dict, products_by_id: dict) -> None:
        organic = [r for r in records if r["sponsorship"].startswith("자발적")]
        header = f"📣 브랜드 언급 영상 {len(records)}건 (광고 표기 없는 자발적 언급 {len(organic)}건)"
        blocks = [{"type": "header", "text": {"type": "plain_text", "text": _trunc(header, 150)}}]
        icon = {"자발적 언급 (추정)": "🌱", "광고 표기 있음": "💰", "우리 협찬 채널": "🤝"}
        # organic first, then by views; Slack allows 50 blocks per message
        ordered = sorted(records, key=lambda r: (not r["sponsorship"].startswith("자발적"), -r["views"]))
        for r in ordered[:40]:
            ai = r.get("ai") or {}
            prods = [products_by_id.get(p, {}).get("name", p) for p in ai.get("product_ids", [])]
            prods += ai.get("other_products", [])
            subs = f"{r['subscribers']:,}명" if r.get("subscribers") is not None else "구독자 비공개"
            line = (f"{icon.get(r['sponsorship'], '•')} *<{r['url']}|{r['title'][:80]}>*\n"
                    f"{r['channel']} ({r['tier']}, {subs}) · 조회수 {r['views']:,} · *{r['sponsorship']}*")
            if r["disclosure"]:
                line += f" ({', '.join(r['disclosure'][:2])})"
            if ai:
                line += f"\n{ai.get('sentiment', '')} · {ai.get('mention_type', '')}"
                if prods:
                    line += f" · 제품: {', '.join(prods[:4])}"
                line += "\n" + tf.md(tf.mention_points(ai), "• ")
            else:
                line += "\n(AI 확인 안 함: 실행당 한도 초과 또는 거절)"
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": _trunc(line)}})
        if len(ordered) > 40:
            blocks.append({"type": "context", "elements": [
                {"type": "mrkdwn", "text": f"외 {len(ordered) - 40}건은 대시보드에서 확인하세요."}]})
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": _trunc(format_mention_stats(stats))}]})
        self.post(header, blocks)

    def no_mentions(self, date: str, stats: dict) -> None:
        self.post(f"🔕 [{date}] 새 브랜드 언급 영상이 없습니다.\n{format_mention_stats(stats)}")

    def mention_failure(self, date: str, detail: str) -> None:
        self.post(f"🚨 [{date}] 브랜드 언급 모니터링이 정상적으로 끝나지 않았습니다.\n원인: {detail}\n"
                  "언급이 없는 것이 아니라 실행 문제이니 확인이 필요합니다.")


def format_mention_stats(stats: dict) -> str:
    lines = [f"새로 확인한 영상 {stats.get('videos_checked', 0)}개 → 브랜드 언급 {stats.get('found', 0)}건"
             f" (자발적 {stats.get('organic', 0)}건)"]
    rejected = stats.get("rejected", {})
    if rejected:
        lines.append("제외: " + ", ".join(f"{k} {v}개" for k, v in sorted(rejected.items(), key=lambda kv: -kv[1])))
    if "youtube_quota" in stats:
        lines.append(f"YouTube 할당량 사용 {stats['youtube_quota']} / 10,000")
    if stats.get("ai_calls"):
        lines.append(f"AI 호출 {stats['ai_calls']}회")
    return "\n".join(lines)


def format_stats(stats: dict) -> str:
    if not stats:
        return "(통계 없음)"
    lines = [f"검토한 채널 {stats.get('channels_checked', 0)}개 → AI 분석 {stats.get('analyzed', 0)}개"
             f" → 신규 후보 {stats.get('found', 0)}명"]
    rejected = stats.get("rejected", {})
    if rejected:
        lines.append("제외 사유: " + ", ".join(f"{k} {v}개" for k, v in
                                           sorted(rejected.items(), key=lambda kv: -kv[1])))
    if "youtube_quota" in stats:
        lines.append(f"YouTube 할당량 사용 {stats['youtube_quota']} / 10,000")
    if stats.get("ai_calls"):
        lines.append(f"AI 호출 {stats['ai_calls']}회 (입력 {stats['ai_input_tokens']:,} / "
                     f"출력 {stats['ai_output_tokens']:,} 토큰)")
    return "\n".join(lines)
