"""HTTP client for portal bulk settlement APIs."""

from __future__ import annotations

import logging
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from bulk_settlement.config import Settings

logger = logging.getLogger(__name__)

PROGRAMMES_ENDPOINT = "/rest/structure/v1/programmeDepartmentAndQuotaLists"
SETTLEMENT_DOWNLOAD_ENDPOINT = "/api/academicFee/v2/report/bulkManualSettlement/downloadData"


class ApiError(Exception):
    """Base exception for portal API failures."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class AuthenticationError(ApiError):
    """Raised when the portal rejects the auth token (401/403)."""


class NotFoundError(ApiError):
    """Raised when an endpoint or requested resource returns 404."""


class RequestTimeoutError(ApiError):
    """Raised when a portal GET request receives no response within the timeout."""


class PortalClient:
    """HTTP client bound to a configured portal domain and auth token."""

    def __init__(
        self,
        settings: Settings,
        session: requests.Session | None = None,
    ) -> None:
        self._settings = settings
        self._owns_session = session is None
        self._catalogue_session = session or self._build_session(
            settings,
            max_retries=settings.max_retries,
        )
        # API 2 uses a dedicated pooled session without retry loops so a hung GET
        # request fails cleanly after download_timeout (default 10s) and moves on.
        self._download_session = session or self._build_session(
            settings,
            max_retries=0,
        )

    @staticmethod
    def _build_session(settings: Settings, max_retries: int) -> requests.Session:
        session = requests.Session()
        session.headers.update(
            {
                settings.auth_header_name: settings.auth_token,
                "Accept": "application/json",
            }
        )

        retry = Retry(
            total=max_retries,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET"}),
            raise_on_status=False,
        )
        adapter = HTTPAdapter(
            max_retries=retry,
            pool_connections=16,
            pool_maxsize=16,
        )
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        return session

    def __enter__(self) -> PortalClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Close underlying HTTP sessions if owned by this client."""
        if self._owns_session:
            self._catalogue_session.close()
            self._download_session.close()

    def _get_json(
        self,
        session: requests.Session,
        path: str,
        timeout: float,
        params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        url = f"{self._settings.domain}{path}"
        headers = {
            self._settings.auth_header_name: self._settings.auth_token,
            "Accept": "application/json",
        }
        logger.debug("GET %s params=%s timeout=%ss", url, params, timeout)

        try:
            response = session.get(
                url,
                params=params,
                headers=headers,
                timeout=timeout,
            )
        except requests.Timeout as exc:
            raise RequestTimeoutError(
                f"No response within {timeout:g}s for {path}."
            ) from exc
        except requests.RequestException as exc:
            raise ApiError(f"Network error while calling {path}: {exc}") from exc

        if response.status_code in (401, 403):
            raise AuthenticationError(
                f"Authentication failed ({response.status_code}) on {path}. "
                "Verify AUTH_TOKEN and AUTH_HEADER_NAME in .env.",
                status_code=response.status_code,
            )
        if response.status_code == 404:
            raise NotFoundError(
                f"Endpoint or resource not found (404) on {path}.",
                status_code=response.status_code,
            )
        if not response.ok:
            snippet = response.text[:300].strip()
            raise ApiError(
                f"Portal API error ({response.status_code}) on {path}: {snippet}",
                status_code=response.status_code,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise ApiError(
                f"Expected JSON response from {path}, got non-JSON body.",
                status_code=response.status_code,
            ) from exc

        if not isinstance(payload, dict):
            raise ApiError(
                f"Unexpected JSON root type {type(payload).__name__} from {path}; expected object.",
                status_code=response.status_code,
            )

        return payload

    def get_programmes(self) -> list[dict[str, Any]]:
        """Fetch the programmes array from the structure API."""
        payload = self._get_json(
            session=self._catalogue_session,
            path=PROGRAMMES_ENDPOINT,
            timeout=self._settings.request_timeout,
        )
        programmes = payload.get("programmes")
        if not isinstance(programmes, list):
            raise ApiError(
                "Response from programmeDepartmentAndQuotaLists is missing a 'programmes' list."
            )
        return programmes

    def download_settlement_data(
        self,
        batch: str | int,
        programme_id: int,
        sequence: str | int,
    ) -> list[dict[str, Any]]:
        """Fetch bulk manual settlement rows for a given batch, programme ID, and sequence."""
        params = {
            "batch": str(batch),
            "programmeId": str(programme_id),
            "sequence": str(sequence),
        }
        payload = self._get_json(
            session=self._download_session,
            path=SETTLEMENT_DOWNLOAD_ENDPOINT,
            timeout=self._settings.download_timeout,
            params=params,
        )
        rows = payload.get("rows")
        if rows is None:
            return []
        if not isinstance(rows, list):
            raise ApiError(
                "Response from bulkManualSettlement/downloadData has non-list 'rows' field."
            )
        return rows
