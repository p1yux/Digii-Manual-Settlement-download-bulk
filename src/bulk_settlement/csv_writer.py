"""CSV export writer (batch & incremental streaming) matching the portal settlement schema."""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

SETTLEMENT_COLUMNS: tuple[str, ...] = (
    "registrationId",
    "applicationNumber",
    "email",
    "feeHeadName",
    "sequence",
    "dueAmount",
    "voucherNumber",
)

DEFAULT_OUTPUT_PREFIX = "Manual Settlement"


def build_timestamp_label(now: datetime | None = None) -> str:
    """Return Windows-safe timestamp string: 'YYYY-MM-DD HH-MM-SS'."""
    return (now or datetime.now()).strftime("%Y-%m-%d %H-%M-%S")


def build_output_filename(
    now: datetime | None = None,
    prefix: str = DEFAULT_OUTPUT_PREFIX,
) -> str:
    """Build a Windows-safe filename: '<prefix> YYYY-MM-DD HH-MM-SS.csv'."""
    clean_prefix = prefix.strip() or DEFAULT_OUTPUT_PREFIX
    return f"{clean_prefix} {build_timestamp_label(now)}.csv"


def _format_cell(value: Any) -> Any:
    if value is None:
        return ""
    return value


class StreamingSettlementCsvWriter:
    """Incremental CSV writer that flushes rows after each API call for crash safety."""

    def __init__(self, output_path: Path) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        self.output_path = output_path
        self._handle = output_path.open("w", encoding="utf-8", newline="")
        self._writer = csv.DictWriter(
            self._handle,
            fieldnames=SETTLEMENT_COLUMNS,
            extrasaction="ignore",
        )
        self._writer.writeheader()
        self._handle.flush()
        self.row_count = 0

    def write_rows(self, rows: Iterable[Mapping[str, Any]]) -> int:
        """Append rows and flush to disk immediately; returns number of rows written."""
        written = 0
        for row in rows:
            self._writer.writerow({col: _format_cell(row.get(col)) for col in SETTLEMENT_COLUMNS})
            written += 1
        if written:
            self._handle.flush()
            self.row_count += written
        return written

    def close(self) -> None:
        self._handle.close()

    def __enter__(self) -> StreamingSettlementCsvWriter:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def write_settlement_csv(
    rows: Iterable[Mapping[str, Any]],
    output_dir: Path | str,
    filename: str | None = None,
    now: datetime | None = None,
    prefix: str = DEFAULT_OUTPUT_PREFIX,
) -> Path:
    """Write settlement rows into a single combined CSV with the 7 API row columns."""
    target_dir = Path(output_dir)
    output_name = filename or build_output_filename(now=now, prefix=prefix)
    output_path = target_dir / output_name
    with StreamingSettlementCsvWriter(output_path) as writer:
        writer.write_rows(rows)
    return output_path
