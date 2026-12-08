"""Short bullet points for the dashboard, Slack and the sheet.

New AI results already come as lists of one-line points. Records analysed before
that change hold one long paragraph instead; those are split into sentences so
every screen shows bullets either way.
"""
import re

_SENT = re.compile(r"(?<=[.!?。])\s+")


def points(value) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [s.strip() for s in _SENT.split(str(value)) if s.strip()]


def vibe_points(rec: dict) -> list[str]:
    return points(rec.get("vibe_points") or rec.get("vibe_description"))


def audience_points(rec: dict) -> list[str]:
    return points(rec.get("audience_points") or rec.get("audience_reaction"))


def pick_reasons(pick: dict) -> list[str]:
    return points(pick.get("reasons") or pick.get("reason"))


def fit(match: dict) -> tuple[str, list[str]]:
    """(one-line verdict, cautions). Old records: first sentence + the rest."""
    if "cautions" in match:
        return match.get("fit_summary", ""), points(match.get("cautions"))
    parts = points(match.get("fit_summary"))
    return (parts[0] if parts else ""), parts[1:]


def mention_points(ai: dict) -> list[str]:
    return points(ai.get("summary_points") or ai.get("summary"))


def md(items: list[str], prefix: str = "- ") -> str:
    return "\n".join(prefix + i for i in items)
