"""Fake YouTube + AI for testing the pipeline without API keys (--mock). Data is invented."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .ai import (EmailDraft, GroupingResult, InfluencerAnalysis, MatchResult, MentionCheck, ProductPick,
                 ProposedGroup, ReviewedProduct, VibeLabel)

_NOW = datetime.now(timezone.utc)

# (id, subscribers, days since last upload, views per video old->new, beauty?)
_CHANNELS = [
    ("UC_mock_glow", 48_000, 2, [20_000, 22_000, 25_000, 30_000, 34_000, 40_000], True),
    ("UC_mock_calm", 230_000, 5, [90_000, 85_000, 80_000, 60_000, 55_000, 50_000], True),
    ("UC_mock_tiny", 3_000, 1, [1_000] * 6, True),            # too small
    ("UC_mock_game", 80_000, 3, [50_000] * 6, False),         # not beauty
    ("UC_mock_idle", 120_000, 90, [30_000] * 6, True),        # inactive
    ("UC_mock_mom", 15_000, 4, [6_000, 6_500, 7_000, 7_200, 8_000, 9_000], True),
]


class MockYouTube:
    def __init__(self):
        self.quota_used = 0

    def search_channel_ids(self, keyword, published_after, max_results=25, lang=None, region=None):
        self.quota_used += 100
        return [c[0] for c in _CHANNELS]

    def get_channels(self, ids):
        self.quota_used += 1
        out = {}
        for cid, subs, *_ in _CHANNELS:
            if cid in ids:
                out[cid] = {"id": cid, "title": cid.replace("UC_mock_", "Mock ").title(),
                            "description": f"Business inquiries: {cid[8:]}@example.com" if subs > 40_000 else "",
                            "custom_url": "", "country": "US", "default_language": "en",
                            "subscribers": subs, "video_count": 100, "view_count": 1,
                            "uploads_playlist": cid}
        return out

    def get_recent_videos(self, playlist, n=15):
        self.quota_used += 2
        _, _, last, views, beauty = next(c for c in _CHANNELS if c[0] == playlist)
        topic = "skincare routine" if beauty else "game walkthrough"
        vids = []
        for i, v in enumerate(reversed(views)):  # newest first
            vids.append({"id": f"{playlist}_v{i}", "title": f"My {topic} #{i}",
                         "description": "#ad sponsored by BrandX" if i == 1 else "",
                         "tags": [], "published_at": (_NOW - timedelta(days=last + 7 * i)).isoformat(),
                         "views": v, "likes": int(v * 0.04), "comments": int(v * 0.004)})
        return vids

    # brand mentions: (id, channel_id, channel, title, description, paid flag)
    _MENTIONS = [
        ("vid_organic", "UC_mock_mom", "Mock Mom", "겨울 보습템 정리 | 밀크터치 크림 3주 써 봄",
         "내돈내산으로 산 밀크터치 크림 후기입니다.", False),
        ("vid_ad", "UC_mock_glow", "Mock Glow", "Milk Touch primer try-on",
         "#ad Thanks to milktouch for sending this.", None),
        ("vid_paid", "UC_mock_calm", "Mock Calm", "Night routine ft. milktouch", "My routine.", True),
        ("vid_official", "UC_mock_brand", "밀크터치 MILKTOUCH", "밀크터치 신제품 소개", "공식 채널", False),
        ("vid_unrelated", "UC_mock_game", "Mock Game", "Boss fight guide", "nothing here", False),
        ("vid_bread", "UC_mock_bake", "Mock Bakery", "Milk touch bread recipe", "soft milk touch bread", False),
    ]

    def search_video_ids(self, keyword, published_after, max_results=50, lang=None, region=None):
        self.quota_used += 100
        return [m[0] for m in self._MENTIONS]

    def get_videos(self, ids):
        self.quota_used += 1
        out = {}
        for i, (vid, cid, ch, title, desc, paid) in enumerate(self._MENTIONS):
            if vid in ids:
                out[vid] = {"id": vid, "title": title, "description": desc, "tags": [], "channel_id": cid,
                            "channel": ch, "published_at": (_NOW - timedelta(days=i % 3)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                            "language": "", "views": 1000 * (6 - i), "likes": 50, "comments": 5,
                            "paid_placement": paid}
        return out

    def get_comments(self, video_id, n=50):
        self.quota_used += 1
        return ["My skin is so dry in winter, what do you use?", "Love this calm vibe",
                "Does it work for pores?"]


class MockAnalyzer:
    def __init__(self):
        self.usage = {"input_tokens": 0, "output_tokens": 0, "calls": 0}

    def _count(self):
        self.usage["calls"] += 1
        self.usage["input_tokens"] += 3000
        self.usage["output_tokens"] += 500

    def describe(self, channel, videos, comments):
        self._count()
        return InfluencerAnalysis(
            vibe_description=f"(mock) {channel['title']}: 차분한 톤으로 루틴을 설명하는 정보형 채널.",
            vibe_points=["(mock) 차분한 톤의 정보형 채널", "(mock) 스킨케어 루틴 영상 중심"],
            vibe_evidence=[videos[0]["title"], comments[0]],
            keywords=["차분함", "정보형", "스킨케어루틴", "건성고민"],
            audience_points=["(mock) 건조함·모공 질문 많음"],
            audience_concerns=["건성", "모공"],
            reviewed_products=[ReviewedProduct(brand="BrandX", product="Toner", video_title=videos[1]["title"],
                                               sponsored=True)],
            content_language="en",
        )

    def group(self, descriptions):
        self._count()
        ids = list(descriptions)
        return GroupingResult(groups=[ProposedGroup(name="정보형", definition="(mock) 성분·루틴 설명 위주",
                                                    member_ids=ids, representative_ids=ids[:2])],
                              notes="(mock)")

    def classify(self, description, taxonomy):
        self._count()
        return VibeLabel(label=taxonomy["groups"][0]["name"], confidence=0.6, reason="(mock)")

    def check_mention(self, video, brand_terms, products, comments):
        self._count()
        bread = "bread" in video["title"].lower()
        return MentionCheck(
            about_brand=not bread, product_ids=[] if bread else [products[0]["id"], "not_a_real_id"],
            other_products=[], mention_type="단독 리뷰", sentiment="긍정",
            summary_points=[f"(mock) {video['channel']}이(가) 사용감 소개", "(mock) 촉촉함 칭찬"], audience_reaction="(mock) 구매 문의 댓글",
            sponsorship_evidence="표시 없음")

    def shorten(self, record):
        from .ai import PickPoints, Shortened
        self._count()
        return Shortened(vibe_points=["(mock) 요약 1", "(mock) 요약 2"], audience_points=["(mock) 반응"],
                         picks=[PickPoints(product_id=p["product_id"], reasons=["(mock) 근거"])
                                for p in record.get("match", {}).get("picks", [])],
                         fit_summary="(mock) 보통", cautions=["(mock) 확인할 점"])

    def shorten_mention(self, ai):
        from .ai import MentionShortened
        self._count()
        return MentionShortened(summary_points=["(mock) 요약"], audience_reaction="(mock) 반응")

    def match_and_draft(self, record, products, sender):
        self._count()
        return MatchResult(
            picks=[ProductPick(product_id=products[0]["id"], reasons=["(mock) 건성 고민 댓글 많음", "(mock) 보습 루틴 영상"])],
            fit_summary="(mock) 적합", cautions=["(mock) 경쟁사 협찬 1건"],
            email=EmailDraft(language="en", subject="(mock) Collaboration proposal",
                             body=f"Hi {record['title']},\n(mock body)\n[조건 협의]"),
        )
