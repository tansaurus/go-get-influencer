"""Commands: discover (06:00), morning-check (09:00), group (step 2), reclassify (step 4)."""
from __future__ import annotations

import os
import traceback
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from . import metrics
from . import textfmt as tf
from .ai import AIRefusal, Analyzer
from .slack import Slack
from .store import Store, now_kst_iso, today_kst
from .youtube import YouTubeClient


class Context:
    def __init__(self, config_path: str, mock: bool = False, dry_run: bool = False):
        self.root = Path(config_path).resolve().parent
        self.cfg = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
        self.mock = mock
        paths = self.cfg["paths"]
        state_file = paths["state"] if not mock else paths["state"].replace(".json", ".mock.json")
        self.store = Store(self.root / state_file)
        self.taxonomy_path = self.root / paths["taxonomy"]
        self.taxonomy_draft_path = self.root / paths["taxonomy_draft"]
        self.products = yaml.safe_load((self.root / paths["products"]).read_text(encoding="utf-8"))["products"]
        self.slack = Slack(os.environ.get("SLACK_WEBHOOK_URL"), dry_run=dry_run)
        # brand-mention reports go to their own Slack channel (falls back to the main one if unset)
        self.mention_slack = Slack(os.environ.get("SLACK_MENTIONS_WEBHOOK_URL") or os.environ.get("SLACK_WEBHOOK_URL"),
                                   dry_run=dry_run)
        self._yt = None
        self._ai = None

    @property
    def yt(self):
        if self._yt is None:
            if self.mock:
                from .mock import MockYouTube
                self._yt = MockYouTube()
            else:
                self._yt = YouTubeClient(os.environ.get("YOUTUBE_API_KEY", ""))
        return self._yt

    @property
    def ai(self):
        if self._ai is None:
            if self.mock:
                from .mock import MockAnalyzer
                self._ai = MockAnalyzer()
            else:
                self._ai = Analyzer(self.cfg["ai"]["model"], self.cfg["ai"]["effort"])
        return self._ai

    def taxonomy(self) -> dict | None:
        """Only name/definition go to the model; examples and members are for the human."""
        if not self.taxonomy_path.exists():
            return None
        tax = yaml.safe_load(self.taxonomy_path.read_text(encoding="utf-8"))
        return {"version": tax.get("version"),
                "groups": [{"name": g["name"], "definition": g["definition"]} for g in tax["groups"]]}


# ---- helpers ----------------------------------------------------------------

def _skip_ids(store: Store, recheck_days: int) -> set[str]:
    """Analysed channels are never re-reported; filtered-out ones are retried after recheck_days."""
    cutoff = (datetime.now(timezone.utc) + timedelta(hours=9) - timedelta(days=recheck_days)).strftime("%Y-%m-%d")
    return {cid for cid, s in store.data["seen"].items()
            if s["result"] == "analyzed" or s["date"] > cutoff}


def _apply_vibe(ctx: Context, rec: dict) -> None:
    tax = ctx.taxonomy()
    if not tax:
        rec.update(vibe_label="미분류 (기준표 없음)", vibe_confidence=None, vibe_reason="",
                   taxonomy_version=None, needs_review=False)
        return
    lab = ctx.ai.classify(rec["vibe_description"], tax)
    threshold = ctx.cfg["ai"]["review_confidence_below"]
    rec.update(vibe_label=lab.label, vibe_confidence=lab.confidence, vibe_reason=lab.reason,
               taxonomy_version=tax.get("version"),
               needs_review=lab.confidence < threshold or lab.label == "해당 없음")


def _ai_stats(ctx: Context) -> dict:
    if ctx._ai is None:
        return {}
    u = ctx.ai.usage
    return {"ai_calls": u["calls"], "ai_input_tokens": u["input_tokens"], "ai_output_tokens": u["output_tokens"]}


def _sync_sheet(ctx: Context, run: dict | None, which: str) -> str:
    """Copy results to the Google Sheet. A sync problem never fails the run; it is logged on the run."""
    from . import sheets
    try:
        status = sheets.sync(ctx.store.data, ctx.products, (which,))
    except Exception as e:
        status = f"failed: {type(e).__name__}: {e}"
        traceback.print_exc()
    print(f"sheet sync ({which}): {status}")
    if run is not None:
        run["sheet_sync"] = status
        ctx.store.save()
    return status


def sync_sheet(ctx: Context) -> int:
    """Manual full copy of influencers + mentions to the sheet."""
    results = [_sync_sheet(ctx, None, w) for w in ("influencers", "mentions")]
    return 1 if any(r.startswith("failed") for r in results) else 0


# ---- discover ---------------------------------------------------------------

def discover(ctx: Context) -> int:
    cfg, store = ctx.cfg, ctx.store
    run = store.start_run()
    store.save()
    stats = {"channels_checked": 0, "analyzed": 0, "found": 0, "rejected": Counter()}
    try:
        s, f, a = cfg["search"], cfg["filters"], cfg["analysis"]
        published_after = (datetime.now(timezone.utc) - timedelta(days=s["published_within_days"])
                           ).strftime("%Y-%m-%dT%H:%M:%SZ")

        # 1) search (100 quota units each)
        # channels that already mentioned us without an ad label go first (warm leads)
        fans = organic_channel_ids(store)
        candidate_ids: list[str] = list(fans)
        for q in s["queries"]:
            for cid in ctx.yt.search_channel_ids(q["keyword"], published_after, s["max_results_per_query"],
                                                 q.get("language"), q.get("region")):
                if cid not in candidate_ids:
                    candidate_ids.append(cid)

        skip = _skip_ids(store, f["recheck_after_days"])
        channels = ctx.yt.get_channels([c for c in candidate_ids if c not in skip])
        already = len([c for c in candidate_ids if c in skip])
        if already:
            stats["rejected"]["이미 검토함"] += already

        survivors = []
        for ch in channels.values():
            stats["channels_checked"] += 1
            store.add_subscribers(ch["id"], ch["subscribers"])
            reason = metrics.prefilter_channel(ch, set(), f)
            if reason:
                stats["rejected"][reason] += 1
                store.mark_seen(ch["id"], reason)
                continue
            videos = ctx.yt.get_recent_videos(ch["uploads_playlist"], a["recent_videos"])
            reason = metrics.postfilter_videos(videos, f)
            if reason:
                stats["rejected"][reason] += 1
                store.mark_seen(ch["id"], reason)
                continue
            survivors.append((ch, videos))

        # rank by engagement and cap paid AI calls per run
        survivors.sort(key=lambda cv: (cv[0]["id"] in fans, metrics.engagement_rate(cv[1])), reverse=True)
        over = survivors[a["max_ai_analyses_per_run"]:]
        survivors = survivors[: a["max_ai_analyses_per_run"]]
        if over:
            stats["rejected"]["AI 분석 한도 초과 (다음 실행에서 재검토)"] += len(over)

        # 2) AI analysis on the few that are left
        products_by_id = {p["id"]: p for p in ctx.products}
        found = []
        for ch, videos in survivors:
            comments: list[str] = []
            for v in videos[: a["videos_for_comments"]]:
                comments += ctx.yt.get_comments(v["id"], a["comments_per_video"])
            try:
                analysis = ctx.ai.describe(ch, videos, comments)
            except AIRefusal as e:
                stats["rejected"][f"AI 분석 거절"] += 1
                store.mark_seen(ch["id"], f"ai_refused: {e}")
                continue
            stats["analyzed"] += 1
            view_ratio = metrics.view_trend_ratio(videos)
            sub_growth = metrics.subscriber_growth(store.data["subscriber_history"].get(ch["id"], []))
            rec = {
                "id": ch["id"], "title": ch["title"], "country": ch["country"],
                "subscribers": ch["subscribers"], "tier": metrics.tier(ch["subscribers"]),
                "engagement_rate": metrics.engagement_rate(videos),
                "view_trend_ratio": view_ratio, "subscriber_growth": sub_growth,
                "trend": metrics.trend_label(view_ratio, sub_growth),
                "sponsored_ratio": metrics.sponsored_ratio(videos),
                "public_emails": metrics.public_emails(ch["description"]),
                "recent_titles": [v["title"] for v in videos[:5]],
                "organic_mentions": fans.get(ch["id"], 0),
                "analyzed_at": now_kst_iso(),
                **analysis.model_dump(),
            }
            _apply_vibe(ctx, rec)
            match = ctx.ai.match_and_draft(rec, ctx.products, cfg["sender"])
            rec["match"] = match.model_dump()
            rec["match"]["picks"] = [p for p in rec["match"]["picks"] if p["product_id"] in products_by_id]
            store.data["influencers"][ch["id"]] = rec
            store.mark_seen(ch["id"], "analyzed")
            if rec["match"]["picks"]:
                found.append(rec)
            else:
                stats["rejected"]["맞는 제품 없음"] += 1

        stats["found"] = len(found)
        stats["youtube_quota"] = ctx.yt.quota_used
        stats.update(_ai_stats(ctx))
        stats["rejected"] = dict(stats["rejected"])
        run.update(status="found" if found else "no_candidates", stats=stats,
                   found=[r["id"] for r in found], finished_at=now_kst_iso())
        store.save()

        if found:  # report immediately; nothing is sent at 09:00
            ctx.slack.new_candidates(found, stats, products_by_id)
            run["reported_at"] = now_kst_iso()
            store.save()
        _sync_sheet(ctx, run, "influencers")
        print(f"discover: {run['status']} | {stats}")
        return 0
    except Exception as e:
        stats["rejected"] = dict(stats["rejected"])
        stats.update(_ai_stats(ctx))
        if ctx._yt is not None:
            stats["youtube_quota"] = ctx.yt.quota_used
        run.update(status="failed", stats=stats, error=f"{type(e).__name__}: {e}",
                   finished_at=now_kst_iso())
        store.save()
        traceback.print_exc()
        return 1


# ---- 09:00 check -----------------------------------------------------------

def morning_check(ctx: Context) -> int:
    date = today_kst()
    run = ctx.store.run_for(date)
    if run is None:
        ctx.slack.failure(date, "오늘 탐색 실행 기록이 없습니다 (스케줄러가 실행되지 않았을 수 있음).")
    elif run["status"] == "running":
        ctx.slack.failure(date, f"{run['started_at']}에 시작한 탐색이 끝나지 않았습니다.")
    elif run["status"] == "failed":
        ctx.slack.failure(date, run.get("error") or "알 수 없는 오류")
    elif run["status"] == "no_candidates":
        ctx.slack.no_candidates(date, run["stats"])
    elif run["status"] == "found" and not run.get("reported_at"):
        ctx.slack.failure(date, "후보는 찾았지만 Slack 보고에 실패했습니다. 로그를 확인하세요.")
    else:
        print(f"morning-check: already reported {len(run['found'])} candidate(s) at {run.get('reported_at')}")
    return 0


# ---- brand mentions ---------------------------------------------------------

ORGANIC = "자발적 언급 (추정)"
DISCLOSED = "광고 표기 있음"
OURS = "우리 협찬 채널"


def sponsorship_label(video: dict, cfg: dict) -> tuple[str, list[str]]:
    """Free, rule-based: our sponsor list > YouTube's paid-promotion flag > disclosure text."""
    hits = metrics.disclosure_hits(video["title"] + "\n" + video["description"])
    if video["paid_placement"]:
        hits = ["유튜브 '유료 광고 포함' 표시"] + hits
    if video["channel_id"] in set(cfg.get("known_sponsored_channel_ids") or []):
        return OURS, hits
    return (DISCLOSED if hits else ORGANIC), hits


def _is_official(video: dict, cfg: dict) -> bool:
    if video["channel_id"] in set(cfg.get("official_channel_ids") or []):
        return True
    name = video["channel"].lower().replace(" ", "")
    return any(t.lower().replace(" ", "") in name for t in cfg["brand_terms"])


def organic_channel_ids(store: Store) -> dict[str, int]:
    """Channels that mentioned us without an ad label -> number of such videos."""
    out: Counter = Counter()
    for m in store.data["mentions"].values():
        if m["sponsorship"] == ORGANIC and (m.get("ai") or {}).get("about_brand", True):
            out[m["channel_id"]] += 1
    return dict(out)


def _check_mention(ctx: Context, v: dict, cfg: dict):
    """AI check of one video. dict = AI result, False = not our brand, None = refused (keep, unchecked)."""
    comments = ctx.yt.get_comments(v["id"], cfg["comments_per_video"])
    try:
        check = ctx.ai.check_mention(v, cfg["brand_terms"], ctx.products, comments)
    except AIRefusal:
        return None
    if not check.about_brand:
        return False
    known = {p["id"] for p in ctx.products}
    ai = check.model_dump()
    ai["product_ids"] = [p for p in check.product_ids if p in known]
    return ai


def _backfill_mentions(ctx: Context, budget: int, skip: set[str] = frozenset()) -> dict:
    """AI-check stored mentions that were over the per-run cap, most viewed first."""
    store, cfg = ctx.store, ctx.cfg["mentions"]
    pending = sorted((m for m in store.data["mentions"].values() if not m.get("ai") and m["video_id"] not in skip),
                     key=lambda m: m.get("views", 0), reverse=True)
    if budget <= 0 or not pending:
        return {"ai_backfilled": 0, "ai_unchecked_left": len(pending)}
    batch = pending[:budget]
    videos = ctx.yt.get_videos([m["video_id"] for m in batch])  # description/tags are not stored
    checked = removed = 0
    for m in batch:
        v = videos.get(m["video_id"])
        if v is None:  # deleted or private now
            continue
        ai = _check_mention(ctx, v, cfg)
        if ai is False:
            del store.data["mentions"][m["video_id"]]
            store.data["mention_seen"][m["video_id"]] = {"date": today_kst(), "result": "not_brand"}
            removed += 1
        elif ai:
            m["ai"] = ai
            checked += 1
    store.save()
    left = sum(1 for m in store.data["mentions"].values() if not m.get("ai"))
    return {"ai_backfilled": checked, "ai_backfill_removed": removed, "ai_unchecked_left": left}


def check_mentions(ctx: Context) -> int:
    """Only the AI check for saved mentions that have none yet (no search: almost no YouTube quota)."""
    cfg = ctx.cfg["mentions"]
    out = _backfill_mentions(ctx, cfg.get("max_backfill_per_run", 50))
    out.update(_ai_stats(ctx), youtube_quota=ctx.yt.quota_used)
    print(f"check-mentions: {out}")
    _sync_sheet(ctx, None, "mentions")
    return 0


def mentions(ctx: Context) -> int:
    """Find videos that mention our brands; label paid vs. organic; report to Slack."""
    cfg, store = ctx.cfg["mentions"], ctx.store
    run = store.start_mention_run()
    store.save()
    stats = {"videos_checked": 0, "found": 0, "organic": 0, "rejected": Counter()}
    try:
        published_after = (datetime.now(timezone.utc) - timedelta(days=cfg["lookback_days"])
                           ).strftime("%Y-%m-%dT%H:%M:%SZ")
        ids: list[str] = []
        for q in cfg["queries"]:
            for vid in ctx.yt.search_video_ids(q["keyword"], published_after, cfg["max_results_per_query"],
                                               q.get("language"), q.get("region")):
                if vid not in ids:
                    ids.append(vid)
        new_ids = [v for v in ids if v not in store.data["mention_seen"]]
        if len(ids) > len(new_ids):
            stats["rejected"]["이미 확인한 영상"] += len(ids) - len(new_ids)
        videos = ctx.yt.get_videos(new_ids)

        candidates, new_seen = [], {}
        for v in videos.values():
            stats["videos_checked"] += 1
            terms = metrics.matched_terms(v, cfg["brand_terms"])
            if not terms:
                reason = "제목·설명에 브랜드명 없음"
            elif _is_official(v, cfg):
                reason = "브랜드 공식 채널"
            else:
                reason = None
            if reason:
                stats["rejected"][reason] += 1
                new_seen[v["id"]] = reason
                continue
            v["matched_terms"] = terms
            candidates.append(v)

        channels = ctx.yt.get_channels(sorted({v["channel_id"] for v in candidates}))
        candidates.sort(key=lambda v: v["views"], reverse=True)
        found = []
        for i, v in enumerate(candidates):
            ch = channels.get(v["channel_id"], {})
            label, evidence = sponsorship_label(v, cfg)
            rec = {
                "video_id": v["id"], "title": v["title"], "url": f"https://www.youtube.com/watch?v={v['id']}",
                "channel_id": v["channel_id"], "channel": v["channel"],
                "subscribers": ch.get("subscribers"), "tier": metrics.tier(ch.get("subscribers")),
                "country": ch.get("country", ""), "published_at": v["published_at"],
                "views": v["views"], "likes": v["likes"], "comments": v["comments"],
                "matched_terms": v["matched_terms"], "sponsorship": label, "disclosure": evidence,
                "paid_placement": v["paid_placement"], "found_at": now_kst_iso(), "ai": None,
            }
            if cfg.get("ai_check") and i < cfg["max_ai_checks_per_run"]:
                ai = _check_mention(ctx, v, cfg)
                if ai is False:
                    stats["rejected"]["AI: 우리 브랜드와 무관"] += 1
                    new_seen[v["id"]] = "not_brand"
                    continue
                rec["ai"] = ai
            new_seen[v["id"]] = "mention"
            found.append(rec)

        # write only after every paid step succeeded, so a failed run is simply retried next time
        for vid, result in new_seen.items():
            store.data["mention_seen"][vid] = {"date": today_kst(), "result": result}
        for rec in found:
            store.data["mentions"][rec["video_id"]] = rec

        # leftover AI budget goes to mentions saved earlier without an AI check (over the cap)
        if cfg.get("ai_check"):
            used = min(len(candidates), cfg["max_ai_checks_per_run"])
            stats.update(_backfill_mentions(ctx, cfg["max_ai_checks_per_run"] - used,
                                            skip={r["video_id"] for r in found}))

        # refresh view counts of recent mentions (1 quota unit per 50 videos)
        cutoff = (datetime.now(timezone.utc) - timedelta(days=cfg["refresh_stats_days"])).isoformat()
        recent = [m["video_id"] for m in store.data["mentions"].values()
                  if m["published_at"] >= cutoff[:19] and m["video_id"] not in {r["video_id"] for r in found}]
        for vid, fresh in ctx.yt.get_videos(recent).items():
            store.data["mentions"][vid].update(views=fresh["views"], likes=fresh["likes"],
                                               comments=fresh["comments"], stats_updated_at=now_kst_iso())

        stats["found"] = len(found)
        stats["organic"] = sum(1 for r in found if r["sponsorship"] == ORGANIC)
        stats["youtube_quota"] = ctx.yt.quota_used
        stats.update(_ai_stats(ctx))
        stats["rejected"] = dict(stats["rejected"])
        run.update(status="found" if found else "no_candidates", stats=stats,
                   found=[r["video_id"] for r in found], finished_at=now_kst_iso())
        store.save()
        if found:
            ctx.mention_slack.new_mentions(found, stats, {p["id"]: p for p in ctx.products})
        else:
            ctx.mention_slack.no_mentions(run["date"], stats)
        run["reported_at"] = now_kst_iso()
        store.save()
        _sync_sheet(ctx, run, "mentions")
        print(f"mentions: {run['status']} | {stats}")
        return 0
    except Exception as e:
        stats["rejected"] = dict(stats["rejected"])
        stats.update(_ai_stats(ctx))
        if ctx._yt is not None:
            stats["youtube_quota"] = ctx.yt.quota_used
        run.update(status="failed", stats=stats, error=f"{type(e).__name__}: {e}", finished_at=now_kst_iso())
        store.save()
        traceback.print_exc()
        try:  # no 09:00 check for this job, so say it right away
            ctx.mention_slack.mention_failure(run["date"], run["error"])
        except Exception:
            traceback.print_exc()
        return 1


# ---- vibe steps 2 and 4 ----------------------------------------------------

def group(ctx: Context) -> int:
    infl = ctx.store.data["influencers"]
    if len(infl) < 5:
        print(f"Only {len(infl)} analysed influencers; collect more before grouping (>= 5, ideally 30+).")
        return 1
    result = ctx.ai.group({cid: r["vibe_description"] for cid, r in infl.items()})
    titles = {cid: r["title"] for cid, r in infl.items()}
    draft = {
        "version": "v1-draft",
        "note": "검토 후 이름·정의를 고치고, 'version'을 v1 등으로 바꿔 taxonomy.yaml로 저장하세요. "
                "members/examples 는 참고용이며 분류에는 groups의 name/definition 만 쓰입니다.",
        "ai_notes": result.notes,
        "groups": [{
            "name": g.name,
            "definition": g.definition,
            "examples": [f"{titles.get(i, i)}: {infl[i]['vibe_description'][:120]}"
                         for i in g.representative_ids if i in infl],
            "members": [titles.get(i, i) for i in g.member_ids],
        } for g in result.groups],
    }
    ctx.taxonomy_draft_path.write_text(yaml.safe_dump(draft, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"Wrote {ctx.taxonomy_draft_path.name} with {len(result.groups)} groups. Edit it, then save as "
          f"{ctx.taxonomy_path.name}.")
    return 0


def reclassify(ctx: Context) -> int:
    tax = ctx.taxonomy()
    if not tax:
        print(f"{ctx.taxonomy_path.name} not found. Run 'group' and save your edited draft first.")
        return 1
    counts: Counter = Counter()
    review = 0
    for rec in ctx.store.data["influencers"].values():
        lab = ctx.ai.classify(rec["vibe_description"], tax)
        rec.update(vibe_label=lab.label, vibe_confidence=lab.confidence, vibe_reason=lab.reason,
                   taxonomy_version=tax["version"],
                   needs_review=lab.confidence < ctx.cfg["ai"]["review_confidence_below"] or lab.label == "해당 없음")
        counts[lab.label] += 1
        review += rec["needs_review"]
    ctx.store.save()
    print(f"Reclassified with taxonomy {tax['version']}: {dict(counts)}; needs review: {review}")
    return 0


# ---- one-off: long paragraphs -> short points -------------------------------

def shorten(ctx: Context) -> int:
    """Rewrite results saved before the bullet-point format. Only touches old records."""
    done, failed = 0, 0
    for rec in ctx.store.data["influencers"].values():
        if "vibe_points" in rec:
            continue
        try:
            s = ctx.ai.shorten(rec)
        except AIRefusal as e:
            failed += 1
            print(f"skip {rec['title']}: {e}")
            continue
        m = rec.setdefault("match", {})
        reasons = {p.product_id: p.reasons for p in s.picks}
        for p in m.get("picks", []):
            p["reasons"] = reasons.get(p["product_id"]) or tf.points(p.get("reason"))
        m["fit_summary"], m["cautions"] = s.fit_summary, s.cautions
        rec["vibe_points"], rec["audience_points"] = s.vibe_points, s.audience_points
        done += 1
    for m in ctx.store.data.get("mentions", {}).values():
        ai = m.get("ai")
        if not ai or "summary_points" in ai or not ai.get("summary"):
            continue
        try:
            s = ctx.ai.shorten_mention(ai)
        except AIRefusal:
            failed += 1
            continue
        ai["summary_points"], ai["audience_reaction"] = s.summary_points, s.audience_reaction
        done += 1
    ctx.store.save()
    u = ctx.ai.usage
    print(f"shorten: rewrote {done} records, failed {failed} | AI calls {u['calls']}, "
          f"tokens in {u['input_tokens']:,} / out {u['output_tokens']:,}")
    _sync_sheet(ctx, None, "influencers")
    _sync_sheet(ctx, None, "mentions")
    return 0 if not failed else 1
