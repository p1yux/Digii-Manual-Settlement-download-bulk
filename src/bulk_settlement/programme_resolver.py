"""Resolve human-readable programme names to portal programme IDs."""

from __future__ import annotations

import difflib
from collections import defaultdict
from dataclasses import dataclass
from typing import Any


class ProgrammeResolutionError(Exception):
    """Raised when a programme name cannot be uniquely resolved."""


@dataclass(frozen=True, slots=True)
class ProgrammeMatch:
    """Resolved programme record from API 1."""

    id: int
    name: str
    code: str | None = None
    department_name: str | None = None


def normalize_text(value: str) -> str:
    """Normalize text for case- and whitespace-insensitive comparison."""
    return " ".join(value.strip().lower().split())


class ProgrammeResolver:
    """Lookup index built from the 'programmes' array of API 1."""

    def __init__(self, programmes: list[dict[str, Any]]) -> None:
        self._exact_index: dict[str, list[ProgrammeMatch]] = defaultdict(list)
        self._norm_index: dict[str, list[ProgrammeMatch]] = defaultdict(list)
        self._all_names: list[str] = []

        for item in programmes:
            if not isinstance(item, dict):
                continue
            if item.get("isDeleted"):
                continue

            prog_id = item.get("id")
            name = item.get("name")
            if prog_id is None or not isinstance(name, str) or not name.strip():
                continue

            match = ProgrammeMatch(
                id=int(prog_id),
                name=name.strip(),
                code=item.get("code"),
                department_name=item.get("departmentName"),
            )
            self._exact_index[match.name].append(match)
            self._norm_index[normalize_text(match.name)].append(match)
            self._all_names.append(match.name)

    def resolve(
        self,
        programme_name: str,
        department_name: str | None = None,
        strict_duplicates: bool = False,
    ) -> list[ProgrammeMatch]:
        """Resolve a programme name (and optional department) to matching ProgrammeMatch entries."""
        cleaned = programme_name.strip()
        if not cleaned:
            raise ProgrammeResolutionError("Programme name cannot be empty.")

        matches = self._exact_index.get(cleaned)
        if not matches:
            matches = self._norm_index.get(normalize_text(cleaned))

        if not matches:
            suggestions = difflib.get_close_matches(cleaned, self._all_names, n=3, cutoff=0.55)
            hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
            raise ProgrammeResolutionError(
                f"Programme {programme_name!r} was not found in portal programme list.{hint}"
            )

        if department_name and department_name.strip():
            target_dept = normalize_text(department_name)
            dept_filtered = [
                m for m in matches
                if m.department_name and normalize_text(m.department_name) == target_dept
            ]
            if not dept_filtered:
                available = ", ".join(m.department_name or "<none>" for m in matches)
                raise ProgrammeResolutionError(
                    f"Programme {programme_name!r} matched {len(matches)} entry/entries, "
                    f"but none in department {department_name!r} (available: {available})."
                )
            matches = dept_filtered

        if strict_duplicates and len(matches) > 1:
            details = ", ".join(
                f"id={m.id} ({m.department_name or 'unknown department'})" for m in matches
            )
            raise ProgrammeResolutionError(
                f"Programme {programme_name!r} matched multiple IDs: {details}. "
                "Specify a department column or omit --strict-duplicates to include all."
            )

        return list(matches)
