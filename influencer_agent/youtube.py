"""YouTube Data API v3 client (official API only, no scraping).

Quota costs (10,000 units/day free):
  search.list = 100, channels/playlistItems/videos/commentThreads.list = 1
"""
from __future__ import annotations

import requests

API = "https://www.googleapis.com/youtube/v3"


class YouTubeError(Exception):
    def __init__(self, message: str, reason: str = ""):
        super().__init__(message)
        self.reason = reason


class YouTubeClient:
    def __init__(self, api_key: str, session: requests.Session | None = None):
        if not api_key:
            raise YouTubeError("YOUTUBE_API_KEY is not set", "missingKey")
        self.api_key = api_key
        self.session = session or requests.Session()
        self.quota_used = 0

    def _get(self, endpoint: str, cost: int, **params) -> dict:
        params["key"] = self.api_key
        resp = self.session.get(f"{API}/{endpoint}", params=params, timeout=30)
        self.quota_used += cost
        if resp.status_code != 200:
            try:
                reason = resp.json()["error"]["errors"][0]["reason"]
            except Exception:
                reason = resp.text[:200]
            raise YouTubeError(f"{endpoint} HTTP {resp.status_code}: {reason}", reason)
        return resp.json()

    # ---- discovery -------------------------------------------------------
    def search_channel_ids(
        self,
        keyword: str,
        published_after: str,
        max_results: int = 25,
        relevance_language: str | None = None,
        region_code: str | None = None,
    ) -> list[str]:
        """Find channels that recently uploaded videos matching the keyword."""
        params = dict(
            part="snippet",
            q=keyword,
            type="video",
            order="relevance",
            publishedAfter=published_after,
            maxResults=min(max_results, 50),
        )
        if relevance_language:
            params["relevanceLanguage"] = relevance_language
        if region_code:
            params["regionCode"] = region_code
        data = self._get("search", 100, **params)
        ids: list[str] = []
        for item in data.get("items", []):
            cid = item["snippet"]["channelId"]
            if cid not in ids:
                ids.append(cid)
        return ids

    def get_channels(self, channel_ids: list[str]) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for i in range(0, len(channel_ids), 50):
            batch = channel_ids[i : i + 50]
            data = self._get(
                "channels", 1, part="snippet,statistics,contentDetails", id=",".join(batch)
            )
            for item in data.get("items", []):
                sn, st = item["snippet"], item.get("statistics", {})
                hidden = st.get("hiddenSubscriberCount", False)
                out[item["id"]] = {
                    "id": item["id"],
                    "title": sn.get("title", ""),
                    "description": sn.get("description", ""),
                    "custom_url": sn.get("customUrl", ""),
                    "country": sn.get("country", ""),
                    "default_language": sn.get("defaultLanguage", ""),
                    "subscribers": None if hidden else int(st.get("subscriberCount", 0)),
                    "video_count": int(st.get("videoCount", 0)),
                    "view_count": int(st.get("viewCount", 0)),
                    "uploads_playlist": item["contentDetails"]["relatedPlaylists"]["uploads"],
                }
        return out

    def get_recent_videos(self, uploads_playlist: str, n: int = 15) -> list[dict]:
        data = self._get(
            "playlistItems", 1, part="contentDetails", playlistId=uploads_playlist,
            maxResults=min(n, 50),
        )
        vids = [it["contentDetails"]["videoId"] for it in data.get("items", [])]
        if not vids:
            return []
        data = self._get("videos", 1, part="snippet,statistics", id=",".join(vids))
        videos = []
        for item in data.get("items", []):
            sn, st = item["snippet"], item.get("statistics", {})
            videos.append({
                "id": item["id"],
                "title": sn.get("title", ""),
                "description": sn.get("description", ""),
                "tags": sn.get("tags", []),
                "published_at": sn.get("publishedAt", ""),
                "views": int(st.get("viewCount", 0)),
                "likes": int(st.get("likeCount", 0)),
                "comments": int(st.get("commentCount", 0)),
            })
        videos.sort(key=lambda v: v["published_at"], reverse=True)
        return videos

    # ---- brand mentions ----------------------------------------------------
    def search_video_ids(
        self,
        keyword: str,
        published_after: str,
        max_results: int = 50,
        relevance_language: str | None = None,
        region_code: str | None = None,
    ) -> list[str]:
        """Newest videos matching the keyword (order=date so nothing recent is buried)."""
        params = dict(part="snippet", q=keyword, type="video", order="date",
                      publishedAfter=published_after, maxResults=min(max_results, 50))
        if relevance_language:
            params["relevanceLanguage"] = relevance_language
        if region_code:
            params["regionCode"] = region_code
        data = self._get("search", 100, **params)
        return [it["id"]["videoId"] for it in data.get("items", []) if it.get("id", {}).get("videoId")]

    _paid_part_ok = True  # flips off if the API ever rejects the paidProductPlacementDetails part

    def get_videos(self, video_ids: list[str]) -> dict[str, dict]:
        """Video details. paid_placement is YouTube's own 'includes paid promotion' flag
        (True/False), or None when the API does not return it."""
        out: dict[str, dict] = {}
        for i in range(0, len(video_ids), 50):
            batch = ",".join(video_ids[i : i + 50])
            parts = "snippet,statistics" + (",paidProductPlacementDetails" if self._paid_part_ok else "")
            try:
                data = self._get("videos", 1, part=parts, id=batch)
            except YouTubeError as e:
                if not self._paid_part_ok or "paidProductPlacement" not in str(e) and e.reason != "invalidPart":
                    raise
                self._paid_part_ok = False
                data = self._get("videos", 1, part="snippet,statistics", id=batch)
            for item in data.get("items", []):
                sn, st = item["snippet"], item.get("statistics", {})
                paid = item.get("paidProductPlacementDetails", {}).get("hasPaidProductPlacement")
                out[item["id"]] = {
                    "id": item["id"],
                    "title": sn.get("title", ""),
                    "description": sn.get("description", ""),
                    "tags": sn.get("tags", []),
                    "channel_id": sn.get("channelId", ""),
                    "channel": sn.get("channelTitle", ""),
                    "published_at": sn.get("publishedAt", ""),
                    "language": sn.get("defaultAudioLanguage") or sn.get("defaultLanguage") or "",
                    "views": int(st.get("viewCount", 0)),
                    "likes": int(st.get("likeCount", 0)),
                    "comments": int(st.get("commentCount", 0)),
                    "paid_placement": paid,
                }
        return out

    def get_comments(self, video_id: str, n: int = 50) -> list[str]:
        """Comment text only. Author names/ids are deliberately not kept."""
        try:
            data = self._get(
                "commentThreads", 1, part="snippet", videoId=video_id,
                maxResults=min(n, 100), order="relevance", textFormat="plainText",
            )
        except YouTubeError as e:
            if e.reason in ("commentsDisabled", "videoNotFound", "forbidden"):
                return []
            raise
        return [
            it["snippet"]["topLevelComment"]["snippet"].get("textDisplay", "")
            for it in data.get("items", [])
        ]
