"""Where the dashboard keeps marketers' review status and memos.

- SheetReviewStore: a Google Sheet tab shared by the whole team (survives app redeploys).
- LocalReviewStore: a JSON file on the machine running the app (fallback, and for demo data).

Sheet layout (header row created automatically):
  tab "reviews":          channel_id | channel | status | memo | updated_by | updated_at
  tab "mention_reviews":  video_id   | video   | status | memo | updated_by | updated_at
"""
from __future__ import annotations

import json
from pathlib import Path

HEADER = ["channel_id", "channel", "status", "memo", "updated_by", "updated_at"]
TAB = "reviews"
MENTION_HEADER = ["video_id", "video", "status", "memo", "updated_by", "updated_at"]
MENTION_TAB = "mention_reviews"


class LocalReviewStore:
    kind = "local"

    def __init__(self, path: Path, name_field: str = "channel"):
        self.path = Path(path)
        self.name_field = name_field

    def load(self) -> dict[str, dict]:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def save(self, cid: str, channel: str, status: str, memo: str, updated_by: str, updated_at: str) -> None:
        data = self.load()
        data[cid] = {self.name_field: channel, "status": status, "memo": memo,
                     "updated_by": updated_by, "updated_at": updated_at}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


class SheetReviewStore:
    kind = "sheet"

    def __init__(self, worksheet, header: list[str] = HEADER):
        self.ws = worksheet
        self.header = header
        self._ensure_header()

    def _ensure_header(self) -> list[list[str]]:
        """An empty sheet comes back as [] or [[]] depending on gspread; write the header in both cases."""
        rows = self.ws.get_all_values()
        if not rows or not any(rows[0]):
            self.ws.update([self.header], "A1", raw=True)
            rows = [list(self.header)] + rows[1:]
        return rows

    @classmethod
    def connect(cls, service_account_info: dict, sheet: str, tab: str = TAB,
                header: list[str] = HEADER) -> "SheetReviewStore":
        import gspread

        gc = gspread.service_account_from_dict(service_account_info)
        sh = gc.open_by_url(sheet) if sheet.startswith("http") else gc.open_by_key(sheet)
        try:
            ws = sh.worksheet(tab)
        except gspread.exceptions.WorksheetNotFound:
            ws = sh.add_worksheet(title=tab, rows=500, cols=len(header))
        return cls(ws, header)

    def load(self) -> dict[str, dict]:
        rows = self.ws.get_all_values()
        out: dict[str, dict] = {}
        for row in rows[1:]:
            row = row + [""] * (len(self.header) - len(row))
            rec = dict(zip(self.header, row))
            key = rec.pop(self.header[0])
            if key:
                out[key] = rec
        return out

    def save(self, cid: str, channel: str, status: str, memo: str, updated_by: str, updated_at: str) -> None:
        # Re-read right before writing so two marketers saving at once don't overwrite each other's rows.
        rows = self._ensure_header()
        values = [[cid, channel, status, memo, updated_by, updated_at]]
        for i, row in enumerate(rows[1:], start=2):
            if row and row[0] == cid:
                self.ws.update(values, f"A{i}:F{i}", raw=True)  # raw: memo text is never run as a formula
                return
        # append under the table that starts at A1 (atomic on Google's side, so simultaneous saves don't collide)
        self.ws.append_row(values[0], value_input_option="RAW", table_range="A1")
