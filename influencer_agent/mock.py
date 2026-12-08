"""Fake YouTube + AI for testing the pipeline without API keys (--mock). Data is invented."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .ai import (EmailDraft, GroupingResult, InfluencerAnalysis, MatchResult, ProductPick,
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
            vibe_evidence=[videos[0]["title"], comments[0]],
            keywords=["차분함", "정보형", "스킨케어루틴", "건성고민"],
            audience_reaction="(mock) 건조함·모공 질문이 많음",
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

    def match_and_draft(self, record, products, sender):
        self._count()
        return MatchResult(
            picks=[ProductPick(product_id=products[0]["id"], reason="(mock) 건성 고민 댓글이 많음")],
            fit_summary="(mock) 적합. 경쟁사 협찬 1건 있음.",
            email=EmailDraft(language="en", subject="(mock) Collaboration proposal",
                             body=f"Hi {record['title']},\n(mock body)\n[조건 협의]"),
        )
