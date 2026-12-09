"""Environment configuration loader and validator."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


class ConfigurationError(Exception):
    """Raised when required configuration values are missing or invalid."""


@dataclass(frozen=True, slots=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    domain: str
    auth_token: str
    auth_header_name: str = "Auth-Token"
    output_prefix: str = "Manual Settlement"
    request_timeout: float = 30.0
    download_timeout: float = 10.0
    max_retries: int = 3
    input_dir: Path = Path("input")
    output_dir: Path = Path("output")
    missing_dir: Path = Path("missing")


def _normalize_domain(raw_domain: str) -> str:
    """Normalize base domain URL with scheme and without trailing slash."""
    domain = raw_domain.strip()
    if not domain:
        raise ConfigurationError("DOMAIN is missing or empty in .env / environment.")

    if not domain.startswith(("http://", "https://")):
        domain = f"https://{domain}"

    return domain.rstrip("/")


def _parse_positive_float(raw: str | None, default: float, name: str) -> float:
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a number, got {raw!r}.") from exc
    if value <= 0:
        raise ConfigurationError(f"{name} must be greater than 0, got {value}.")
    return value


def _parse_non_negative_int(raw: str | None, default: int, name: str) -> int:
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer, got {raw!r}.") from exc
    if value < 0:
        raise ConfigurationError(f"{name} must be >= 0, got {value}.")
    return value


def load_settings(env_path: Path | str | None = None) -> Settings:
    """Load and validate configuration from .env and process environment."""
    dotenv_target = Path(env_path) if env_path is not None else Path(".env")
    if env_path is not None and not dotenv_target.is_file():
        raise ConfigurationError(f"Environment file not found: {dotenv_target}")

    if dotenv_target.is_file():
        load_dotenv(dotenv_path=dotenv_target, override=False)

    domain = _normalize_domain(os.getenv("DOMAIN", ""))
    auth_token = os.getenv("AUTH_TOKEN", "").strip()
    if not auth_token:
        raise ConfigurationError("AUTH_TOKEN is missing or empty in .env / environment.")

    auth_header_name = os.getenv("AUTH_HEADER_NAME", "Auth-Token").strip() or "Auth-Token"
    output_prefix = os.getenv("OUTPUT_PREFIX", "Manual Settlement").strip() or "Manual Settlement"
    request_timeout = _parse_positive_float(
        os.getenv("REQUEST_TIMEOUT"), default=30.0, name="REQUEST_TIMEOUT"
    )
    download_timeout = _parse_positive_float(
        os.getenv("DOWNLOAD_TIMEOUT"), default=10.0, name="DOWNLOAD_TIMEOUT"
    )
    max_retries = _parse_non_negative_int(
        os.getenv("MAX_RETRIES"), default=3, name="MAX_RETRIES"
    )
    input_dir_raw = os.getenv("INPUT_DIR", "input").strip() or "input"
    output_dir_raw = os.getenv("OUTPUT_DIR", "output").strip() or "output"
    missing_dir_raw = os.getenv("MISSING_DIR", "missing").strip() or "missing"

    return Settings(
        domain=domain,
        auth_token=auth_token,
        auth_header_name=auth_header_name,
        output_prefix=output_prefix,
        request_timeout=request_timeout,
        download_timeout=download_timeout,
        max_retries=max_retries,
        input_dir=Path(input_dir_raw),
        output_dir=Path(output_dir_raw),
        missing_dir=Path(missing_dir_raw),
    )
