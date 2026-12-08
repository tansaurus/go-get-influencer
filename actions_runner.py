"""Start the GitHub Actions workflow from the dashboard, and read its recent runs.

Needs a GitHub fine-grained token in Streamlit secrets (never in the repo):
  github_token = "..."   # this repository only, permission "Actions: Read and write"
  github_repo  = "owner/name"   # optional, defaults to DEFAULT_REPO
"""
from __future__ import annotations

from dataclasses import dataclass

import requests

DEFAULT_REPO = "tansaurus/go-get-influencer"
WORKFLOW = "daily.yml"
API = "https://api.github.com"


@dataclass
class Run:
    command: str
    status: str        # queued / in_progress / completed
    conclusion: str    # success / failure / cancelled / "" while running
    created_at: str    # ISO, UTC
    url: str
    id: int = 0

    @property
    def active(self) -> bool:
        return self.status != "completed"


@dataclass
class Step:
    name: str
    status: str          # queued / in_progress / completed
    conclusion: str
    started_at: str      # ISO, UTC, "" if not started


# workflow step name -> (label shown to marketers, share of the whole run)
# "Run" is the actual search + AI work and takes most of the time.
STEP_INFO = [
    ("Set up job", "준비", 3), ("actions/checkout", "준비", 2), ("actions/setup-python", "설치", 5),
    ("pip install", "설치", 10), ("Pick command", "준비", 1), ("Run", "검색·AI 분석 중", 70),
    ("Save state", "결과 저장", 6), ("Post ", "마무리", 2), ("Complete job", "마무리", 1),
]


def _info(step_name: str) -> tuple[str, int]:
    info = {key: (label, weight) for key, label, weight in STEP_INFO}
    if step_name == "Run":
        return info["Run"]
    if step_name.startswith("Post "):  # "Post Run actions/checkout@v5" is cleanup, not checkout
        return info["Post "]
    for key, (label, weight) in info.items():
        if key not in ("Run", "Post ") and key in step_name:
            return label, weight
    return "진행 중", 1


def progress(steps: list[Step], elapsed_in_step: float, expected_run_seconds: float) -> tuple[float, str]:
    """(0..1, label of the current step). The long 'Run' step is estimated from elapsed time (max 95%)."""
    total = sum(_info(s.name)[1] for s in steps) or 1
    done, label = 0.0, "대기 중"
    for s in steps:
        name, weight = _info(s.name)
        if s.status == "completed":
            done += weight
        elif s.status == "in_progress":
            label = name
            frac = min(elapsed_in_step / expected_run_seconds, 0.95) if s.name == "Run" else 0.5
            done += weight * frac
            break
        else:
            break
    return min(done / total, 0.99), label


class ActionsClient:
    def __init__(self, token: str, repo: str = DEFAULT_REPO, session: requests.Session | None = None):
        self.repo = repo
        self.http = session or requests.Session()
        self.http.headers.update({"Authorization": f"Bearer {token}",
                                  "Accept": "application/vnd.github+json",
                                  "X-GitHub-Api-Version": "2022-11-28"})

    def dispatch(self, command: str, ref: str = "main") -> None:
        r = self.http.post(f"{API}/repos/{self.repo}/actions/workflows/{WORKFLOW}/dispatches",
                           json={"ref": ref, "inputs": {"command": command}}, timeout=20)
        if r.status_code != 204:
            raise RuntimeError(f"GitHub {r.status_code}: {r.text[:200]}")

    def recent_runs(self, n: int = 5) -> list[Run]:
        r = self.http.get(f"{API}/repos/{self.repo}/actions/workflows/{WORKFLOW}/runs",
                          params={"per_page": n}, timeout=20)
        if r.status_code != 200:
            raise RuntimeError(f"GitHub {r.status_code}: {r.text[:200]}")
        return [Run(command=(w.get("display_title") or "").replace("influencer-agent: ", ""),
                    status=w["status"], conclusion=w.get("conclusion") or "",
                    created_at=w["created_at"], url=w["html_url"], id=w.get("id", 0))
                for w in r.json().get("workflow_runs", [])]

    def steps(self, run_id: int) -> list[Step]:
        r = self.http.get(f"{API}/repos/{self.repo}/actions/runs/{run_id}/jobs", timeout=20)
        if r.status_code != 200:
            raise RuntimeError(f"GitHub {r.status_code}: {r.text[:200]}")
        jobs = r.json().get("jobs", [])
        if not jobs:
            return []
        return [Step(s["name"], s["status"], s.get("conclusion") or "", s.get("started_at") or "")
                for s in jobs[0].get("steps", [])]
