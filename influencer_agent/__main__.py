"""python -m influencer_agent <command> [--mock] [--dry-run] [--config config.yaml]"""
import argparse
import sys

from .pipeline import (Context, check_mentions, discover, group, mentions, morning_check, reclassify, shorten,
                       sync_sheet)

COMMANDS = {
    "discover": discover,          # 06:00: search -> filter -> AI -> report if found
    "mentions": mentions,          # brand-mention videos, paid vs. organic -> Slack digest
    "check-mentions": check_mentions,  # AI check for saved mentions that were over the per-run cap
    "morning-check": morning_check,  # 09:00: report 'none found' or failure
    "group": group,                # vibe step 2 -> taxonomy_draft.yaml
    "reclassify": reclassify,      # vibe step 4 with taxonomy.yaml
    "sync-sheet": sync_sheet,      # copy all results to the Google Sheet (also done after each run)
    "shorten": shorten,            # one-off: rewrite old long-paragraph results as short points
}


def main() -> int:
    p = argparse.ArgumentParser(prog="influencer_agent")
    p.add_argument("command", choices=COMMANDS)
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--mock", action="store_true", help="fake YouTube/AI data, no API keys needed")
    p.add_argument("--dry-run", action="store_true", help="print Slack messages instead of sending")
    args = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ctx = Context(args.config, mock=args.mock, dry_run=args.dry_run)
    return COMMANDS[args.command](ctx)


if __name__ == "__main__":
    sys.exit(main())
