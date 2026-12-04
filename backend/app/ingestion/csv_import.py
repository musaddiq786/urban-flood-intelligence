"""CSV parsing. One file may mix categories; each row has a `category` column.

Example header:
category,source,observed_at,lat,lon,intensity_mm_per_hr,accumulated_mm
Empty cells are treated as "not provided".
"""
import csv
import io
from dataclasses import dataclass

from app.ingestion.payloads import Category

MAX_ROWS = 5000


@dataclass
class CsvRow:
    row_number: int  # 1-based, header is row 1, first data row is 2
    category: Category | None
    raw: dict
    error: str | None = None


class CsvFormatError(ValueError):
    """The file as a whole is unusable (not row-level problems)."""


def parse_csv(content: bytes | str) -> list[CsvRow]:
    text = content.decode("utf-8-sig") if isinstance(content, bytes) else content
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "category" not in reader.fieldnames:
        raise CsvFormatError("CSV must have a header row that includes a 'category' column")
    rows: list[CsvRow] = []
    for i, record in enumerate(reader, start=2):
        if len(rows) >= MAX_ROWS:
            raise CsvFormatError(f"CSV has more than {MAX_ROWS} rows; split the file")
        cells = {k.strip(): (v.strip() if isinstance(v, str) else v)
                 for k, v in record.items() if k}
        raw_category = (cells.pop("category", "") or "").upper()
        raw = {k: v for k, v in cells.items() if v not in ("", None)}
        try:
            category = Category(raw_category)
        except ValueError:
            rows.append(CsvRow(i, None, raw, f"unknown category '{raw_category}'"))
            continue
        # The `category` column picks the data type, so a complaint's own kind (WATERLOGGING,
        # BLOCKED_DRAIN, ...) goes in `complaint_category` and is renamed here.
        if category is Category.COMPLAINT and "complaint_category" in raw:
            raw["category"] = raw.pop("complaint_category").upper()
        rows.append(CsvRow(i, category, raw))
    return rows
