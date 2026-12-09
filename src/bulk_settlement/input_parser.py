"""Input payload parser supporting Excel (.xlsx/.xlsm), CSV, TSV, and plain text."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl import load_workbook


class InputParseError(Exception):
    """Raised when the input payload file is missing, unreadable, or malformed."""


@dataclass(frozen=True, slots=True)
class SettlementQuery:
    """Single requested (programme, batch, sequence) lookup from the input sheet/text."""

    row_number: int
    programme_name: str
    batch: str
    sequence: str
    department_name: str | None = None


_PROGRAMME_ALIASES = frozenset({
    "programme",
    "program",
    "programme_name",
    "program_name",
    "course",
    "course_name",
})
_BATCH_ALIASES = frozenset({
    "batch",
    "batch_year",
    "year",
    "joining_year",
    "academic_year",
})
_SEQUENCE_ALIASES = frozenset({
    "sequence",
    "seq",
    "sem",
    "semester",
    "installment",
})
_DEPARTMENT_ALIASES = frozenset({
    "department",
    "department_name",
    "dept",
})


def _normalize_header(value: Any) -> str:
    if value is None:
        return ""
    cleaned = re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower())
    return cleaned.strip("_")


def _clean_cell(value: Any) -> str:
    """Normalize spreadsheet/text cell values, converting integer-like floats (2026.0 -> '2026')."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value)
    text = str(value).strip()
    if re.fullmatch(r"\d+\.0+", text):
        return text.split(".", maxsplit=1)[0]
    return text


def _split_sequences(raw_sequence: str) -> list[str]:
    """Allow comma/semicolon-separated sequences like '1, 2' in a single row."""
    parts = [part.strip() for part in re.split(r"[,;]+", raw_sequence) if part.strip()]
    return parts or [raw_sequence.strip()]


def _map_header_columns(row_values: list[str]) -> dict[str, int] | None:
    """Return mapping of canonical field -> column index if row looks like a header."""
    normalized = [_normalize_header(col) for col in row_values]
    col_map: dict[str, int] = {}

    for idx, col in enumerate(normalized):
        if not col:
            continue
        if col in _PROGRAMME_ALIASES and "programme" not in col_map:
            col_map["programme"] = idx
        elif col in _BATCH_ALIASES and "batch" not in col_map:
            col_map["batch"] = idx
        elif col in _SEQUENCE_ALIASES and "sequence" not in col_map:
            col_map["sequence"] = idx
        elif col in _DEPARTMENT_ALIASES and "department" not in col_map:
            col_map["department"] = idx

    if {"programme", "batch", "sequence"}.issubset(col_map):
        return col_map
    return None


def _build_queries_from_rows(
    rows: list[tuple[int, list[str]]],
    require_header: bool,
) -> list[SettlementQuery]:
    non_empty = [(row_num, vals) for row_num, vals in rows if any(v.strip() for v in vals)]
    if not non_empty:
        raise InputParseError("Input file contains no data rows.")

    first_row_num, first_vals = non_empty[0]
    col_map = _map_header_columns(first_vals)

    if col_map is not None:
        data_rows = non_empty[1:]
    else:
        if require_header:
            raise InputParseError(
                f"Row {first_row_num} does not contain required headers "
                "(programme name, batch year, sequence)."
            )
        if len(first_vals) < 3:
            raise InputParseError(
                f"Row {first_row_num} must have at least 3 columns "
                "(programme name, batch year, sequence)."
            )
        col_map = {"programme": 0, "batch": 1, "sequence": 2}
        if len(first_vals) >= 4:
            col_map["department"] = 3
        data_rows = non_empty

    if not data_rows:
        raise InputParseError("Input file has headers but no payload rows.")

    queries: list[SettlementQuery] = []
    for row_num, vals in data_rows:
        def _get(field: str) -> str:
            idx = col_map.get(field)
            if idx is None or idx >= len(vals):
                return ""
            return vals[idx].strip()

        programme_name = _get("programme")
        batch = _get("batch")
        raw_sequence = _get("sequence")
        department = _get("department") or None

        missing = [
            name
            for name, val in (
                ("programme name", programme_name),
                ("batch year", batch),
                ("sequence", raw_sequence),
            )
            if not val
        ]
        if missing:
            raise InputParseError(
                f"Row {row_num} is missing required value(s): {', '.join(missing)}."
            )

        for seq in _split_sequences(raw_sequence):
            queries.append(
                SettlementQuery(
                    row_number=row_num,
                    programme_name=programme_name,
                    batch=batch,
                    sequence=seq,
                    department_name=department,
                )
            )

    return queries


def _read_excel(path: Path, sheet_name: str | None) -> list[tuple[int, list[str]]]:
    workbook = load_workbook(filename=path, read_only=True, data_only=True)
    try:
        if sheet_name is not None:
            if sheet_name not in workbook.sheetnames:
                raise InputParseError(
                    f"Sheet {sheet_name!r} not found in {path.name}. "
                    f"Available sheets: {', '.join(workbook.sheetnames)}"
                )
            sheet = workbook[sheet_name]
        else:
            sheet = workbook.active

        rows: list[tuple[int, list[str]]] = []
        for row_num, raw_row in enumerate(sheet.iter_rows(values_only=True), start=1):
            rows.append((row_num, [_clean_cell(cell) for cell in raw_row]))
        return rows
    finally:
        workbook.close()


def _read_delimited(path: Path, delimiter: str) -> list[tuple[int, list[str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, delimiter=delimiter)
        return [
            (row_num, [_clean_cell(cell) for cell in raw_row])
            for row_num, raw_row in enumerate(reader, start=1)
        ]


def _detect_text_delimiter(lines: list[str]) -> str:
    for line in lines:
        for candidate in ("\t", "|", ";", ","):
            if candidate in line:
                return candidate
    return ","


def _read_text(path: Path) -> list[tuple[int, list[str]]]:
    raw_lines = path.read_text(encoding="utf-8-sig").splitlines()
    active_lines = [
        (idx, line)
        for idx, line in enumerate(raw_lines, start=1)
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not active_lines:
        raise InputParseError("Text input file is empty.")

    delimiter = _detect_text_delimiter([line for _, line in active_lines])
    rows: list[tuple[int, list[str]]] = []
    for row_num, line in active_lines:
        parsed = next(csv.reader([line], delimiter=delimiter))
        rows.append((row_num, [_clean_cell(cell) for cell in parsed]))
    return rows


def parse_payload_file(
    path: Path | str,
    sheet_name: str | None = None,
) -> list[SettlementQuery]:
    """Parse an input Excel, CSV, TSV, or delimited text file into SettlementQuery items."""
    file_path = Path(path)
    if not file_path.is_file():
        raise InputParseError(f"Input file not found: {file_path}")

    suffix = file_path.suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        rows = _read_excel(file_path, sheet_name=sheet_name)
        return _build_queries_from_rows(rows, require_header=True)
    if suffix == ".csv":
        rows = _read_delimited(file_path, delimiter=",")
        return _build_queries_from_rows(rows, require_header=False)
    if suffix == ".tsv":
        rows = _read_delimited(file_path, delimiter="\t")
        return _build_queries_from_rows(rows, require_header=False)
    if suffix == ".txt":
        rows = _read_text(file_path)
        return _build_queries_from_rows(rows, require_header=False)

    raise InputParseError(
        f"Unsupported input file format {suffix!r}. Supported formats: .xlsx, .xlsm, .csv, .tsv, .txt"
    )


SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({".xlsx", ".xlsm", ".csv", ".tsv", ".txt"})


def discover_input_file(input_dir: Path | str) -> Path:
    """Find the payload file in input_dir when no explicit file argument is passed."""
    folder = Path(input_dir)
    if not folder.is_dir():
        raise InputParseError(
            f"Input folder does not exist: {folder}. Create it and paste your CSV/Excel file inside."
        )

    candidates = sorted(
        path
        for path in folder.iterdir()
        if path.is_file()
        and not path.name.startswith("~$")
        and path.suffix.lower() in SUPPORTED_EXTENSIONS
    )
    if not candidates:
        raise InputParseError(
            f"No payload file found in {folder}/.\n"
            "Paste your Excel (.xlsx) or CSV/TXT file into the 'input' folder and run: python main.py"
        )
    if len(candidates) > 1:
        names = "\n  - ".join(str(p) for p in candidates)
        raise InputParseError(
            f"Multiple payload files found in {folder}/:\n  - {names}\n"
            "Keep only one file in 'input/' or specify which file to run, e.g.: "
            f"python main.py \"{candidates[0]}\""
        )
    return candidates[0]
