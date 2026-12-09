"""Bulk Manual Settlement export automation package."""

from bulk_settlement.client import (
    ApiError,
    AuthenticationError,
    NotFoundError,
    PortalClient,
    RequestTimeoutError,
)
from bulk_settlement.config import ConfigurationError, Settings, load_settings
from bulk_settlement.csv_writer import (
    SETTLEMENT_COLUMNS,
    StreamingSettlementCsvWriter,
    build_output_filename,
    write_settlement_csv,
)
from bulk_settlement.input_parser import (
    InputParseError,
    SettlementQuery,
    discover_input_file,
    parse_payload_file,
)
from bulk_settlement.programme_resolver import ProgrammeMatch, ProgrammeResolutionError, ProgrammeResolver
from bulk_settlement.report_writer import MissingRecord, RecordLogEntry
from bulk_settlement.runner import RunSummary, run_settlement_export

__all__ = [
    "ApiError",
    "AuthenticationError",
    "ConfigurationError",
    "InputParseError",
    "MissingRecord",
    "NotFoundError",
    "PortalClient",
    "ProgrammeMatch",
    "ProgrammeResolutionError",
    "ProgrammeResolver",
    "RecordLogEntry",
    "RequestTimeoutError",
    "RunSummary",
    "SETTLEMENT_COLUMNS",
    "Settings",
    "SettlementQuery",
    "StreamingSettlementCsvWriter",
    "build_output_filename",
    "discover_input_file",
    "load_settings",
    "parse_payload_file",
    "run_settlement_export",
    "write_settlement_csv",
]
