"""Where the dashboard keeps marketers' review status and memos.

- SheetReviewStore: a Google Sheet tab shared by the whole team (survives app redeploys).
- LocalReviewStore: a JSON file on the machine running the app (fallback, and for demo data).

Sheet layout (header row created automatically, and extended when a column is added):
  tab "reviews":          channel_id | channel | status | memo | updated_by | updated_at | vibe
  tab "mention_reviews":  video_id   | video   | status | memo | updated_by | updated_at | products
The 7th column is what a person decided over the AI:
  vibe:     the vibe group a marketer confirmed for an influencer the AI was unsure about
            (filled = checked, the "사람 확인 필요" flag goes away)
  products: product names entered by hand when a video's text did not name the product
  empty = keep what the agent decided.
"""
from __future__ import annotations

import json
from pathlib import Path

HEADER = ["channel_id", "channel", "status", "memo", "updated_by", "updated_at", "vibe"]
TAB = "reviews"
MENTION_HEADER = ["video_id", "video", "status", "memo", "updated_by", "updated_at", "products"]
MENTION_TAB = "mention_reviews"


class LocalReviewStore:
    kind = "local"

    def __init__(self, path: Path, name_field: str = "channel"):
        self.path = Path(path)
        self.name_field = name_field
        self.extra_field = "products" if name_field == "video" else "vibe"

    def load(self) -> dict[str, dict]:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def save(self, cid: str, channel: str, status: str, memo: str, updated_by: str, updated_at: str,
             extra: str | None = None) -> None:
        """extra: the 7th column (vibe / products); None keeps what was saved before."""
        data = self.load()
        old = data.get(cid, {})
        data[cid] = {self.name_field: channel, "status": status, "memo": memo,
                     "updated_by": updated_by, "updated_at": updated_at}
        value = old.get(self.extra_field) if extra is None else extra
        if value is not None:
            data[cid][self.extra_field] = value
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
        if not rows or not any(rows[0]) or rows[0][:len(self.header)] != self.header:
            # empty sheet, or one made before a column was added (vibe, products): (re)write the header row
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

    def save(self, cid: str, channel: str, status: str, memo: str, updated_by: str, updated_at: str,
             extra: str | None = None) -> None:
        """extra: the 7th column (vibe / products); None leaves that cell as it is."""
        # Re-read right before writing so two marketers saving at once don't overwrite each other's rows.
        rows = self._ensure_header()
        values = [[cid, channel, status, memo, updated_by, updated_at]]
        if extra is not None and len(self.header) > 6:
            values[0].append(extra)
        last = "ABCDEFGHIJ"[len(values[0]) - 1]
        for i, row in enumerate(rows[1:], start=2):
            if row and row[0] == cid:
                self.ws.update(values, f"A{i}:{last}{i}", raw=True)  # raw: memo text is never run as a formula
                return
        # append under the table that starts at A1 (atomic on Google's side, so simultaneous saves don't collide)
        self.ws.append_row(values[0], value_input_option="RAW", table_range="A1")

    def update_export_cells(self, tab: str, key_col: str, key: str, values: dict[str, str]) -> bool:
        """Write cells of the agent's export tab (e.g. the mentions table) right away, so the sheet
        shows a marketer's edit before the next run rewrites the tab. False if the row isn't there."""
        import gspread
        try:
            ws = self.ws.spreadsheet.worksheet(tab)
        except gspread.exceptions.WorksheetNotFound:
            return False
        rows = ws.get_all_values()
        if not rows or key_col not in rows[0]:
            return False
        k = rows[0].index(key_col)
        for i, row in enumerate(rows[1:], start=2):
            if len(row) > k and row[k] == key:
                for col, value in values.items():
                    if col in rows[0]:
                        ws.update_cell(i, rows[0].index(col) + 1, value)
                return True
        return False
