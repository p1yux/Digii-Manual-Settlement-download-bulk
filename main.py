"""CLI entry point for Bulk Manual Settlement export automation."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from bulk_settlement import (  # noqa: E402
    ApiError,
    ConfigurationError,
    InputParseError,
    PortalClient,
    ProgrammeResolutionError,
    discover_input_file,
    load_settings,
    run_settlement_export,
)


def _configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%H:%M:%S",
    )


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Automate bulk manual settlement downloads into a combined CSV. "
            "Paste your payload file (.xlsx, .csv, .tsv, or .txt) inside 'input/' "
            "and run 'python main.py'."
        ),
    )
    parser.add_argument(
        "input_file",
        nargs="?",
        type=Path,
        default=None,
        help="Optional path to payload file. If omitted, auto-picks the file inside 'input/'.",
    )
    parser.add_argument(
        "--sheet",
        dest="sheet_name",
        default=None,
        help="Excel worksheet name to read (defaults to the active sheet).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory for generated CSV & status log (defaults to OUTPUT_DIR or 'output').",
    )
    parser.add_argument(
        "--missing-dir",
        type=Path,
        default=None,
        help="Directory for missed/failed payload export (defaults to MISSING_DIR or 'missing').",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=None,
        help="Path to a custom .env file (defaults to .env in current working directory).",
    )
    parser.add_argument(
        "--fail-fast",
        action="store_true",
        help="Stop immediately on the first resolution or API error instead of logging to missing/.",
    )
    parser.add_argument(
        "--strict-duplicates",
        action="store_true",
        help="Fail if a programme name matches multiple programme IDs instead of querying all of them.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse input and resolve programme IDs via API 1 without downloading rows or writing files.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the CLI workflow and return an OS exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.verbose)

    try:
        settings = load_settings(env_path=args.env_file)
        input_path = args.input_file or discover_input_file(settings.input_dir)
        output_dir = args.output_dir or settings.output_dir
        missing_dir = args.missing_dir or settings.missing_dir

        with PortalClient(settings) as client:
            summary = run_settlement_export(
                input_path=input_path,
                client=client,
                output_dir=output_dir,
                missing_dir=missing_dir,
                output_prefix=settings.output_prefix,
                sheet_name=args.sheet_name,
                strict_duplicates=args.strict_duplicates,
                fail_fast=args.fail_fast,
                dry_run=args.dry_run,
            )
    except (ConfigurationError, InputParseError, ProgrammeResolutionError, ApiError) as exc:
        logging.getLogger(__name__).error("%s", exc)
        return 1

    print("\n================ RUN SUMMARY ================")
    print(f"Input file        : {summary.input_path}")
    print(f"Input records     : {summary.input_queries}")
    print(f"Downloaded (>0)   : {summary.downloaded_tasks}")
    print(f"Empty (0 rows)    : {summary.empty_tasks}")
    print(f"Missed (timeout)  : {summary.missed_tasks}")
    print(f"Errors            : {summary.error_tasks}")
    print(f"Duplicate skipped : {summary.duplicate_skipped}")
    print(f"Total CSV rows    : {summary.total_rows}")
    print(f"Duration          : {summary.duration_seconds:.2f}s")
    if not args.dry_run:
        if summary.output_path is not None:
            print(f"Output CSV        : {summary.output_path}")
        if summary.log_path is not None:
            print(f"Status Log        : {summary.log_path}")
        if summary.missing_file_path is not None:
            print(f"Missing Payload   : {summary.missing_file_path}")
        else:
            print("Missing Payload   : None (all records processed)")
    print("=============================================")

    return 1 if (summary.missed_tasks + summary.error_tasks) > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
