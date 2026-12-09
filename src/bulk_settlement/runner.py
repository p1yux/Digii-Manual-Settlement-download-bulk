"""End-to-end orchestration for bulk manual settlement downloads."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from bulk_settlement.client import ApiError, AuthenticationError, PortalClient, RequestTimeoutError
from bulk_settlement.csv_writer import (
    DEFAULT_OUTPUT_PREFIX,
    StreamingSettlementCsvWriter,
    build_output_filename,
)
from bulk_settlement.input_parser import SettlementQuery, parse_payload_file
from bulk_settlement.programme_resolver import (
    ProgrammeMatch,
    ProgrammeResolutionError,
    ProgrammeResolver,
)
from bulk_settlement.report_writer import (
    MissingRecord,
    RecordLogEntry,
    write_missing_payload_file,
    write_status_log_file,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class RunSummary:
    """Aggregate summary of a settlement export run."""

    input_path: Path
    input_queries: int
    downloaded_tasks: int
    empty_tasks: int
    missed_tasks: int
    error_tasks: int
    duplicate_skipped: int
    total_rows: int
    duration_seconds: float
    output_path: Path | None = None
    log_path: Path | None = None
    missing_file_path: Path | None = None
    entries: list[RecordLogEntry] = field(default_factory=list)
    missing_records: list[MissingRecord] = field(default_factory=list)


def _resolve_query_programmes(
    query: SettlementQuery,
    resolver: ProgrammeResolver,
    strict_duplicates: bool,
) -> list[ProgrammeMatch]:
    return resolver.resolve(
        programme_name=query.programme_name,
        department_name=query.department_name,
        strict_duplicates=strict_duplicates,
    )


def run_settlement_export(
    input_path: Path | str,
    client: PortalClient,
    output_dir: Path | str,
    missing_dir: Path | str,
    output_prefix: str = DEFAULT_OUTPUT_PREFIX,
    sheet_name: str | None = None,
    strict_duplicates: bool = False,
    fail_fast: bool = False,
    dry_run: bool = False,
    now: datetime | None = None,
) -> RunSummary:
    """Parse payload, resolve programme IDs, stream rows to CSV, and write status/missing files."""
    run_timestamp = now or datetime.now()
    run_started = time.perf_counter()
    source_path = Path(input_path)

    queries = parse_payload_file(source_path, sheet_name=sheet_name)
    total_queries = len(queries)
    logger.info("Loaded %d payload record(s) from %s.", total_queries, source_path)

    logger.info("Fetching programme catalogue from portal API 1...")
    programmes = client.get_programmes()
    logger.info("Received %d programme record(s) from API 1.", len(programmes))

    resolver = ProgrammeResolver(programmes)

    entries: list[RecordLogEntry] = []
    missing_records: list[MissingRecord] = []
    seen_keys: set[tuple[int, str, str]] = set()

    downloaded_tasks = 0
    empty_tasks = 0
    missed_tasks = 0
    error_tasks = 0
    duplicate_skipped = 0

    output_csv_path: Path | None = None
    csv_writer: StreamingSettlementCsvWriter | None = None

    if not dry_run:
        output_csv_path = Path(output_dir) / build_output_filename(
            now=run_timestamp,
            prefix=output_prefix,
        )
        csv_writer = StreamingSettlementCsvWriter(output_csv_path)

    auth_aborted_reason: str | None = None

    try:
        for idx, query in enumerate(queries, start=1):
            if auth_aborted_reason is not None:
                entries.append(
                    RecordLogEntry(
                        row_number=query.row_number,
                        programme_name=query.programme_name,
                        batch=query.batch,
                        sequence=query.sequence,
                        department_name=query.department_name,
                        programme_id=None,
                        status="MISSED",
                        error=auth_aborted_reason,
                    )
                )
                missing_records.append(MissingRecord(query=query, reason=auth_aborted_reason))
                missed_tasks += 1
                continue

            try:
                matches = _resolve_query_programmes(
                    query=query,
                    resolver=resolver,
                    strict_duplicates=strict_duplicates,
                )
            except ProgrammeResolutionError as exc:
                reason = str(exc)
                logger.error(
                    "[%d/%d] RESOLVE ERROR | Row %d | %s (batch=%s, seq=%s) -> %s",
                    idx,
                    total_queries,
                    query.row_number,
                    query.programme_name,
                    query.batch,
                    query.sequence,
                    reason,
                )
                if fail_fast:
                    raise
                entries.append(
                    RecordLogEntry(
                        row_number=query.row_number,
                        programme_name=query.programme_name,
                        batch=query.batch,
                        sequence=query.sequence,
                        department_name=query.department_name,
                        programme_id=None,
                        status="ERROR",
                        error=reason,
                    )
                )
                missing_records.append(MissingRecord(query=query, reason=reason))
                error_tasks += 1
                continue

            if len(matches) > 1:
                ids = ", ".join(f"{m.id} ({m.department_name or 'no dept'})" for m in matches)
                logger.warning(
                    "[%d/%d] Row %d: Programme %r matched multiple IDs [%s]; querying all.",
                    idx,
                    total_queries,
                    query.row_number,
                    query.programme_name,
                    ids,
                )

            for match in matches:
                dedup_key = (match.id, query.batch, query.sequence)
                if dedup_key in seen_keys:
                    duplicate_skipped += 1
                    logger.info(
                        "[%d/%d] SKIPPED (duplicate) | %s (id=%d, batch=%s, seq=%s)",
                        idx,
                        total_queries,
                        match.name,
                        match.id,
                        query.batch,
                        query.sequence,
                    )
                    entries.append(
                        RecordLogEntry(
                            row_number=query.row_number,
                            programme_name=query.programme_name,
                            batch=query.batch,
                            sequence=query.sequence,
                            department_name=query.department_name,
                            programme_id=match.id,
                            status="DUPLICATE_SKIPPED",
                        )
                    )
                    continue

                seen_keys.add(dedup_key)

                if dry_run:
                    logger.info(
                        "[%d/%d] DRY RUN | id=%-4d | batch=%s | seq=%s | %s",
                        idx,
                        total_queries,
                        match.id,
                        query.batch,
                        query.sequence,
                        match.name,
                    )
                    entries.append(
                        RecordLogEntry(
                            row_number=query.row_number,
                            programme_name=query.programme_name,
                            batch=query.batch,
                            sequence=query.sequence,
                            department_name=query.department_name,
                            programme_id=match.id,
                            status="DOWNLOADED",
                        )
                    )
                    downloaded_tasks += 1
                    continue

                call_started = time.perf_counter()
                try:
                    rows = client.download_settlement_data(
                        batch=query.batch,
                        programme_id=match.id,
                        sequence=query.sequence,
                    )
                except AuthenticationError as exc:
                    elapsed = time.perf_counter() - call_started
                    reason = str(exc)
                    logger.error(
                        "[%d/%d] AUTH ERROR (%.2fs) | id=%d | %s -> %s",
                        idx,
                        total_queries,
                        elapsed,
                        match.id,
                        match.name,
                        reason,
                    )
                    if fail_fast:
                        raise
                    missing_query = (
                        SettlementQuery(
                            row_number=query.row_number,
                            programme_name=query.programme_name,
                            batch=query.batch,
                            sequence=query.sequence,
                            department_name=match.department_name or query.department_name,
                        )
                        if len(matches) > 1
                        else query
                    )
                    entries.append(
                        RecordLogEntry(
                            row_number=query.row_number,
                            programme_name=query.programme_name,
                            batch=query.batch,
                            sequence=query.sequence,
                            department_name=missing_query.department_name,
                            programme_id=match.id,
                            status="ERROR",
                            elapsed_seconds=elapsed,
                            error=reason,
                        )
                    )
                    missing_records.append(MissingRecord(query=missing_query, reason=reason))
                    error_tasks += 1
                    auth_aborted_reason = "Aborted remaining calls after authentication failure (401/403)."
                    break
                except RequestTimeoutError as exc:
                    elapsed = time.perf_counter() - call_started
                    reason = str(exc)
                    logger.warning(
                        "[%d/%d] MISSED (no response in %.2fs) | id=%d | batch=%s | seq=%s | %s",
                        idx,
                        total_queries,
                        elapsed,
                        match.id,
                        query.batch,
                        query.sequence,
                        match.name,
                    )
                    if fail_fast:
                        raise
                    missing_query = (
                        SettlementQuery(
                            row_number=query.row_number,
                            programme_name=query.programme_name,
                            batch=query.batch,
                            sequence=query.sequence,
                            department_name=match.department_name or query.department_name,
                        )
                        if len(matches) > 1
                        else query
                    )
                    entries.append(
                        RecordLogEntry(
                            row_number=query.row_number,
                            programme_name=query.programme_name,
                            batch=query.batch,
                            sequence=query.sequence,
                            department_name=missing_query.department_name,
                            programme_id=match.id,
                            status="MISSED",
                            elapsed_seconds=elapsed,
                            error=reason,
                        )
                    )
                    missing_records.append(MissingRecord(query=missing_query, reason=reason))
                    missed_tasks += 1
                    continue
                except ApiError as exc:
                    elapsed = time.perf_counter() - call_started
                    reason = str(exc)
                    logger.error(
                        "[%d/%d] API ERROR (%.2fs) | id=%d | batch=%s | seq=%s | %s -> %s",
                        idx,
                        total_queries,
                        elapsed,
                        match.id,
                        query.batch,
                        query.sequence,
                        match.name,
                        reason,
                    )
                    if fail_fast:
                        raise
                    missing_query = (
                        SettlementQuery(
                            row_number=query.row_number,
                            programme_name=query.programme_name,
                            batch=query.batch,
                            sequence=query.sequence,
                            department_name=match.department_name or query.department_name,
                        )
                        if len(matches) > 1
                        else query
                    )
                    entries.append(
                        RecordLogEntry(
                            row_number=query.row_number,
                            programme_name=query.programme_name,
                            batch=query.batch,
                            sequence=query.sequence,
                            department_name=missing_query.department_name,
                            programme_id=match.id,
                            status="ERROR",
                            elapsed_seconds=elapsed,
                            error=reason,
                        )
                    )
                    missing_records.append(MissingRecord(query=missing_query, reason=reason))
                    error_tasks += 1
                    continue

                elapsed = time.perf_counter() - call_started
                assert csv_writer is not None
                written = csv_writer.write_rows(rows)
                if written > 0:
                    downloaded_tasks += 1
                    status = "DOWNLOADED"
                    logger.info(
                        "[%d/%d] OK (%d rows, %.2fs, total=%d) | id=%d | batch=%s | seq=%s | %s",
                        idx,
                        total_queries,
                        written,
                        elapsed,
                        csv_writer.row_count,
                        match.id,
                        query.batch,
                        query.sequence,
                        match.name,
                    )
                else:
                    empty_tasks += 1
                    status = "EMPTY"
                    logger.info(
                        "[%d/%d] EMPTY (0 rows, %.2fs) | id=%d | batch=%s | seq=%s | %s",
                        idx,
                        total_queries,
                        elapsed,
                        match.id,
                        query.batch,
                        query.sequence,
                        match.name,
                    )

                entries.append(
                    RecordLogEntry(
                        row_number=query.row_number,
                        programme_name=query.programme_name,
                        batch=query.batch,
                        sequence=query.sequence,
                        department_name=query.department_name,
                        programme_id=match.id,
                        status=status,
                        rows_downloaded=written,
                        elapsed_seconds=elapsed,
                    )
                )
    finally:
        if csv_writer is not None:
            csv_writer.close()

    total_rows = csv_writer.row_count if csv_writer is not None else 0
    total_duration = time.perf_counter() - run_started

    missing_file_path: Path | None = None
    log_path: Path | None = None

    if not dry_run:
        missing_file_path = write_missing_payload_file(
            missing_records=missing_records,
            missing_dir=missing_dir,
            source_input_path=source_path,
            now=run_timestamp,
        )
        log_path = write_status_log_file(
            entries=entries,
            missing_records=missing_records,
            output_dir=output_dir,
            input_path=source_path,
            output_csv_path=output_csv_path,
            missing_file_path=missing_file_path,
            total_rows_exported=total_rows,
            duration_seconds=total_duration,
            now=run_timestamp,
            output_prefix=output_prefix,
        )

    return RunSummary(
        input_path=source_path,
        input_queries=total_queries,
        downloaded_tasks=downloaded_tasks,
        empty_tasks=empty_tasks,
        missed_tasks=missed_tasks,
        error_tasks=error_tasks,
        duplicate_skipped=duplicate_skipped,
        total_rows=total_rows,
        duration_seconds=total_duration,
        output_path=output_csv_path,
        log_path=log_path,
        missing_file_path=missing_file_path,
        entries=entries,
        missing_records=missing_records,
    )
