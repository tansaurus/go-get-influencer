"""JSON state file: seen channels, influencer records, subscriber history, run log."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))  # Korea has no DST


def today_kst() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d")


def now_kst_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.data = {}
        self.data.setdefault("seen", {})            # channel_id -> {date, result}
        self.data.setdefault("influencers", {})     # channel_id -> record (AI-analysed only)
        self.data.setdefault("subscriber_history", {})  # channel_id -> [[date, subs], ...]
        self.data.setdefault("runs", [])            # newest last
        self.data.setdefault("mentions", {})        # video_id -> brand-mention record
        self.data.setdefault("mention_seen", {})    # video_id -> date (incl. rejected, so they're not re-checked)
        self.data.setdefault("mention_runs", [])    # newest last

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    # seen
    @property
    def seen_ids(self) -> set[str]:
        return set(self.data["seen"])

    def mark_seen(self, cid: str, result: str) -> None:
        self.data["seen"][cid] = {"date": today_kst(), "result": result}

    # subscriber history (one point per day)
    def add_subscribers(self, cid: str, subs: int | None) -> list[list]:
        hist = self.data["subscriber_history"].setdefault(cid, [])
        day = today_kst()
        if hist and hist[-1][0] == day:
            hist[-1][1] = subs
        else:
            hist.append([day, subs])
        return hist

    # runs
    def start_run(self) -> dict:
        run = {"date": today_kst(), "started_at": now_kst_iso(), "status": "running",
               "stats": {}, "found": [], "error": None}
        self.data["runs"].append(run)
        self.data["runs"] = self.data["runs"][-60:]
        return run

    def start_mention_run(self) -> dict:
        run = {"date": today_kst(), "started_at": now_kst_iso(), "status": "running",
               "stats": {}, "found": [], "error": None}
        self.data["mention_runs"].append(run)
        self.data["mention_runs"] = self.data["mention_runs"][-90:]
        return run

    def run_for(self, date: str) -> dict | None:
        runs = [r for r in self.data["runs"] if r["date"] == date]
        return runs[-1] if runs else None
