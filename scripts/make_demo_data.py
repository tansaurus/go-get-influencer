"""가상 데모 데이터 생성 (data/demo_state.json). 실제 채널이 아닙니다.

python scripts/make_demo_data.py
"""
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
random.seed(7)

# (title, country, subs, trend, vibe, keywords, concerns, lang, product ids)
PEOPLE = [
    ("Demo · Glow Diary", "US", 48_000, "상승", "차분한 정보형", ["차분함", "성분분석", "스킨케어루틴", "20대타깃"], ["건성", "모공"], "en",
     ["mt_bakuchiol_pore_blur_primer"]),
    ("Demo · Seoul Mood", "US", 230_000, "하락", "트렌디 글램", ["글램", "파티메이크업", "펄립", "숏폼강세"], ["지속력", "번들거림"], "en",
     ["mt_ornament_prism_shine_pearl_gloss"]),
    ("Demo · Hana Beauty", "JP", 15_000, "상승", "청순 내추럴", ["청순", "내추럴", "데일리메이크업", "학생타깃"], ["건조함", "자연스러운혈색"], "ja",
     ["mt_dew_satin_sheer_lip_gloss", "mt_dewy_fit_glow_serum_blush"]),
    ("Demo · Skin Lab Notes", "US", 92_000, "정체", "차분한 정보형", ["성분분석", "피부과학", "리뷰신뢰", "30대타깃"], ["트러블", "민감성"], "en",
     ["mt_white_tea_tree_laha_trouble_serum"]),
    ("Demo · Lip Lover Mia", "US", 31_000, "상승", "트렌디 글램", ["립덕후", "스와치", "숏폼강세", "컬러추천"], ["립지속력", "묻어남"], "en",
     ["mt_silver_veil_tissue_off_lip_tattoo"]),
    ("Demo · Tokyo Morning", "JP", 64_000, "정체", "청순 내추럴", ["모닝루틴", "청순", "브이로그", "직장인"], ["피지", "톤업"], "ja",
     ["mt_allday_pore_cover_cc_uv_cushion_base"]),
    ("Demo · Bare Face Club", "US", 8_000, "상승", "가성비 리뷰어", ["가성비", "솔직리뷰", "대학생", "드럭스토어"], ["트러블", "모공"], "en",
     ["mt_white_tea_tree_laha_trouble_serum"]),
    ("Demo · Calm Skin Room", "US", 150_000, "상승", "힐링 루틴", ["ASMR", "힐링", "스킨케어루틴", "수면전루틴"], ["건조함", "진정"], "en",
     ["mt_hedera_green_hyaluron_calming_cream"]),
    ("Demo · Kawaii Makeup", "JP", 410_000, "하락", "트렌디 글램", ["아이돌메이크업", "K팝", "화려함", "10대타깃"], ["지속력"], "ja",
     ["mt_black_peel_off_lip_tattoo"]),
    ("Demo · Mama Glow", "US", 22_000, "정체", "육아맘 일상", ["육아맘", "간편루틴", "솔직리뷰", "시간절약"], ["건조함", "간편함"], "en",
     ["mt_soft_edge_dual_eyebrow"]),
    ("Demo · Dewy Days", "US", 57_000, "상승", "청순 내추럴", ["물광", "글래스스킨", "청순", "베이스맛집"], ["건조한베이스", "광채"], "en",
     ["mt_glutathione_aurora_illuminating_primer", "mt_dewy_glass_skin_foundation"]),
    ("Demo · Brow Studio", "US", 12_500, "판단 불가", "가성비 리뷰어", ["눈썹", "튜토리얼", "초보메이크업", "가성비"], ["눈썹메이크업"], "en",
     ["mt_soft_edge_dual_eyebrow"]),
]


def main():
    now = datetime.now(KST)
    products = {}
    state = {"seen": {}, "influencers": {}, "subscriber_history": {}, "runs": []}
    for i, (title, country, subs, trend, vibe, kws, concerns, lang, picks) in enumerate(PEOPLE):
        cid = f"UC_DEMO_{i:02d}"
        analyzed = now - timedelta(days=random.randint(0, 25))
        growth = {"상승": 0.012, "정체": 0.0, "하락": -0.008, "판단 불가": 0.0}[trend]
        hist, s = [], subs / (1 + growth) ** 14
        for d in range(14, -1, -2):
            hist.append([(now - timedelta(days=d)).strftime("%Y-%m-%d"), int(s)])
            s *= (1 + growth) ** 2
        hist[-1][1] = subs
        state["subscriber_history"][cid] = hist if trend != "판단 불가" else hist[-1:]
        state["seen"][cid] = {"date": analyzed.strftime("%Y-%m-%d"), "result": "analyzed"}
        needs_review = random.random() < 0.25
        state["influencers"][cid] = {
            "id": cid, "title": title, "country": country, "subscribers": subs,
            "tier": "나노" if subs < 10_000 else "마이크로" if subs < 100_000 else "매크로" if subs < 1_000_000 else "메가",
            "engagement_rate": round(random.uniform(0.025, 0.09), 4),
            "view_trend_ratio": None, "subscriber_growth": growth * 14, "trend": trend,
            "sponsored_ratio": round(random.choice([0, 0.07, 0.13, 0.2, 0.33]), 2),
            "public_emails": [] if i % 3 == 0 else [f"demo{i}@example.com"],
            "recent_titles": [f"(데모) 영상 제목 {j}" for j in range(1, 6)],
            "analyzed_at": analyzed.isoformat(timespec="seconds"),
            "vibe_description": f"(데모) {vibe} 성향의 채널. " + ", ".join(kws[:3]) + " 콘텐츠가 중심이고 시청자는 "
                                + "·".join(concerns) + " 고민을 자주 이야기한다.",
            "vibe_points": [f"(데모) {vibe} 성향의 채널", "(데모) " + "·".join(kws[:3]) + " 콘텐츠 중심",
                            "(데모) 시청자 고민: " + "·".join(concerns)],
            "vibe_evidence": ["(데모) 근거 영상 제목", "(데모) 근거 댓글 인용"],
            "keywords": kws,
            "audience_points": ["(데모) 사용법 질문 많음", "(데모) 구매 의향 댓글 다수"],
            "audience_concerns": concerns,
            "reviewed_products": [{"brand": "BrandX", "product": "Cushion", "video_title": "(데모) 쿠션 비교",
                                   "sponsored": i % 2 == 0}],
            "content_language": lang,
            "vibe_label": vibe, "vibe_confidence": round(random.uniform(0.55, 0.95), 2),
            "vibe_reason": "(데모)", "taxonomy_version": "v1", "needs_review": needs_review,
            "match": {
                "picks": [{"product_id": p, "reasons": [f"(데모) 시청자 고민 '{concerns[0]}'과 맞음",
                                                        "(데모) 채널 분위기와 제품 톤 일치"]} for p in picks],
                "fit_summary": "(데모) 적합",
                "cautions": ["(데모) 경쟁 브랜드 협찬 이력 낮음"],
                "email": {"language": lang, "subject": "(Demo) Collaboration proposal from milktouch",
                          "body": f"Hi {title},\n\n(데모 메일 본문)\n\n[조건 협의]\n\n[담당자 이름]"},
            },
        }
    for d in range(14, -1, -1):
        date = (now - timedelta(days=d)).strftime("%Y-%m-%d")
        status = random.choices(["found", "no_candidates", "failed"], [0.45, 0.45, 0.1])[0]
        found = random.randint(1, 3) if status == "found" else 0
        state["runs"].append({
            "date": date, "started_at": f"{date}T06:0{random.randint(0, 9)}:00+09:00", "status": status,
            "stats": {"channels_checked": random.randint(60, 140), "analyzed": found + random.randint(0, 2),
                      "found": found, "youtube_quota": random.randint(520, 700),
                      "ai_calls": (found + 1) * 3 if status != "failed" else 0},
            "found": [], "error": "YouTubeError: search HTTP 403: quotaExceeded" if status == "failed" else None,
        })
    # brand mentions (fictional)
    titles = ["(데모) 겨울 보습템 정리 | 밀크터치 크림 3주 후기", "(Demo) Milk Touch primer try-on",
              "(데모) 올리브영 하울 10가지", "(Demo) Glass skin base with milktouch", "(デモ) ミルクタッチ リップ比較",
              "(데모) 출근 5분 메이크업", "(Demo) My honest drugstore favorites", "(데모) 트러블 피부 진정 루틴"]
    kinds = ["자발적 언급 (추정)", "광고 표기 있음", "우리 협찬 채널"]
    types = ["단독 리뷰", "하울·구매품", "루틴 속 사용", "여러 제품 비교", "짧은 언급"]
    pids = [p for row in PEOPLE for p in row[8]]
    state["mentions"], state["mention_seen"], state["mention_runs"] = {}, {}, []
    for j in range(22):
        title, country, subs = PEOPLE[j % len(PEOPLE)][:3]
        cid = f"UC_DEMO_{j % len(PEOPLE):02d}" if j % 3 else f"UC_DEMO_FAN_{j:02d}"
        kind = random.choices(kinds, [0.55, 0.3, 0.15])[0]
        pub = now - timedelta(days=random.randint(0, 28), hours=random.randint(0, 23))
        subs_ = subs if j % 3 else random.randint(2_000, 40_000)
        vid = f"DEMO_VID_{j:02d}"
        state["mentions"][vid] = {
            "video_id": vid, "title": titles[j % len(titles)], "url": "", "channel_id": cid,
            "channel": title if j % 3 else f"Demo · Fan Channel {j}", "subscribers": subs_,
            "tier": "나노" if subs_ < 10_000 else "마이크로" if subs_ < 100_000 else "매크로" if subs_ < 1_000_000 else "메가",
            "country": country, "published_at": pub.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "views": random.randint(800, 120_000), "likes": random.randint(30, 4000), "comments": random.randint(2, 300),
            "matched_terms": ["밀크터치"], "sponsorship": kind,
            "disclosure": ["#광고"] if kind == "광고 표기 있음" else [], "paid_placement": kind != "자발적 언급 (추정)",
            "found_at": pub.isoformat(timespec="seconds"),
            "ai": {"about_brand": True, "product_ids": random.sample(pids, k=random.choice([1, 1, 2])),
                   "other_products": [], "mention_type": random.choice(types),
                   "sentiment": random.choices(["긍정", "중립", "혼합", "부정"], [0.6, 0.2, 0.12, 0.08])[0],
                   "summary_points": ["(데모) 발림성·촉촉함 칭찬", "(데모) 가격 대비 만족"],
                   "audience_reaction": "(데모) 어디서 사는지 묻는 댓글이 많음",
                   "sponsorship_evidence": "#광고" if kind == "광고 표기 있음" else "표시 없음"},
        }
    for d in range(14, -1, -1):
        date = (now - timedelta(days=d)).strftime("%Y-%m-%d")
        found = random.randint(0, 4)
        state["mention_runs"].append({
            "date": date, "started_at": f"{date}T05:3{random.randint(0, 9)}:00+09:00",
            "status": "found" if found else "no_candidates",
            "stats": {"videos_checked": random.randint(20, 60), "found": found, "organic": found // 2,
                      "youtube_quota": random.randint(400, 420), "ai_calls": found},
            "found": [], "error": None})

    out = ROOT / "data/demo_state.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {out} ({len(PEOPLE)} demo influencers)")


if __name__ == "__main__":
    main()
