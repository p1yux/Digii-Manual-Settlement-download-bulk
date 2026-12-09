"""Writers for missed-record payload files and side-by-side execution status logs."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from openpyxl import Workbook

from bulk_settlement.csv_writer import DEFAULT_OUTPUT_PREFIX, build_timestamp_label
from bulk_settlement.input_parser import SettlementQuery

RecordStatus = Literal["DOWNLOADED", "EMPTY", "MISSED", "ERROR", "DUPLICATE_SKIPPED"]


@dataclass(frozen=True, slots=True)
class RecordLogEntry:
    """Per-record outcome recorded in the terminal and status log file."""

    row_number: int
    programme_name: str
    batch: str
    sequence: str
    department_name: str | None
    programme_id: int | None
    status: RecordStatus
    rows_downloaded: int = 0
    elapsed_seconds: float = 0.0
    error: str | None = None


@dataclass(frozen=True, slots=True)
class MissingRecord:
    """Payload row that could not be downloaded and should be retried later."""

    query: SettlementQuery
    reason: str


def write_missing_payload_file(
    missing_records: list[MissingRecord],
    missing_dir: Path | str,
    source_input_path: Path | str,
    now: datetime | None = None,
) -> Path | None:
    """Write missed records into missing/ using the same format/columns as the input payload."""
    if not missing_records:
        return None

    target_dir = Path(missing_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    timestamp = build_timestamp_label(now)
    include_department = any(item.query.department_name for item in missing_records)
    headers = ["programme name", "batch year", "sequence"]
    if include_department:
        headers.append("department")

    def _row_values(item: MissingRecord) -> list[str]:
        vals = [item.query.programme_name, item.query.batch, item.query.sequence]
        if include_department:
            vals.append(item.query.department_name or "")
        return vals

    source_suffix = Path(source_input_path).suffix.lower()
    if source_suffix in {".xlsx", ".xlsm"}:
        out_path = target_dir / f"Missing Payload {timestamp}.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Missing Payload"
        sheet.append(headers)
        for item in missing_records:
            sheet.append(_row_values(item))
        workbook.save(out_path)
        workbook.close()
        return out_path

    out_path = target_dir / f"Missing Payload {timestamp}.csv"
    with out_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        for item in missing_records:
            writer.writerow(_row_values(item))
    return out_path


def write_status_log_file(
    entries: list[RecordLogEntry],
    missing_records: list[MissingRecord],
    output_dir: Path | str,
    input_path: Path | str,
    output_csv_path: Path | None,
    missing_file_path: Path | None,
    total_rows_exported: int,
    duration_seconds: float,
    now: datetime | None = None,
    output_prefix: str = DEFAULT_OUTPUT_PREFIX,
) -> Path:
    """Write a detailed status log file side-by-side with the output CSV."""
    target_dir = Path(output_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    timestamp = build_timestamp_label(now)
    clean_prefix = output_prefix.strip() or DEFAULT_OUTPUT_PREFIX
    log_path = target_dir / f"{clean_prefix} {timestamp} - Log.txt"

    downloaded_count = sum(1 for e in entries if e.status == "DOWNLOADED")
    empty_count = sum(1 for e in entries if e.status == "EMPTY")
    missed_count = sum(1 for e in entries if e.status == "MISSED")
    error_count = sum(1 for e in entries if e.status == "ERROR")
    skipped_count = sum(1 for e in entries if e.status == "DUPLICATE_SKIPPED")

    lines: list[str] = [
        "BULK MANUAL SETTLEMENT - RUN STATUS LOG",
        "=" * 72,
        f"Timestamp              : {timestamp}",
        f"Input Payload          : {input_path}",
        f"Output CSV             : {output_csv_path or 'N/A (dry run)'}",
        f"Missing Payload File   : {missing_file_path or 'None (0 missed/failed)'}",
        f"Total Duration         : {duration_seconds:.2f}s",
        "",
        "SUMMARY",
        "-" * 72,
        f"Total Input Records    : {len(entries)}",
        f"Downloaded (>0 rows)   : {downloaded_count}",
        f"Empty (0 rows)         : {empty_count}",
        f"Missed (Timeout/NoResp): {missed_count}",
        f"Errors (API/Resolve)   : {error_count}",
        f"Duplicate Skipped      : {skipped_count}",
        f"Total CSV Rows Saved   : {total_rows_exported}",
        "",
    ]

    if missing_records:
        lines.extend(
            [
                "MISSED / FAILED RECORDS",
                "-" * 72,
            ]
        )
        for item in missing_records:
            q = item.query
            lines.append(
                f"Row {q.row_number} | {q.programme_name} | batch={q.batch} | seq={q.sequence} -> {item.reason}"
            )
        lines.append("")

    lines.extend(
        [
            "PER-RECORD STATUS",
            "-" * 72,
        ]
    )
    for entry in entries:
        prog_id_label = str(entry.programme_id) if entry.programme_id is not None else "-"
        base = (
            f"Row {entry.row_number:>4} | {entry.status:<17} | "
            f"progId={prog_id_label:<5} | rows={entry.rows_downloaded:<5} | "
            f"{entry.elapsed_seconds:>5.2f}s | {entry.programme_name} "
            f"(batch={entry.batch}, seq={entry.sequence})"
        )
        if entry.error:
            base = f"{base} | ERROR: {entry.error}"
        lines.append(base)

    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return log_path
