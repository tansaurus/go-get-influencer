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

    @property
    def active(self) -> bool:
        return self.status != "completed"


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
                    created_at=w["created_at"], url=w["html_url"])
                for w in r.json().get("workflow_runs", [])]
