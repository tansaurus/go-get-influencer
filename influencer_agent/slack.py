"""Slack Incoming Webhook reporting. With dry_run, messages are printed instead."""
from __future__ import annotations

import json

import requests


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
                f"• *{products_by_id.get(p['product_id'], {}).get('name', p['product_id'])}* — {p['reason']}"
                for p in r["match"]["picks"]
            ) or "• 적합한 제품 없음"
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
                    f"*분위기:* {r['vibe_label']}{vibe_conf}{review_flag}\n{r['vibe_description']}\n"
                    f"*키워드:* {' '.join('#' + k for k in r.get('keywords', []))}\n"
                    f"*시청자 반응:* {r['audience_reaction']}\n"
                    f"*최근 리뷰 제품:* {products}\n"
                    f"*협찬 표시 비율:* {r['sponsored_ratio']:.0%}  ·  *연락처:* {contact}"
                )}},
                {"type": "section", "text": {"type": "mrkdwn", "text": _trunc(
                    f"*추천 제품*\n{picks}\n*적합도:* {r['match']['fit_summary']}")}},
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
