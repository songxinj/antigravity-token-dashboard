"""Workspace URI parsing, label disambiguation, and ISO-8601 UTC timestamp helpers."""

from __future__ import annotations

import json
import os
import re
import urllib.parse
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from collector.core.constants import (
    NO_WORKSPACE_LABEL,
    SIBLING_DIR_NAMES,
    WIN_DRIVE_URI_RE,
)
from collector.core.records import is_valid_record_ts

_ISO_PY39_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[Tt ](\d{2}:\d{2}:\d{2})(?:\.(\d+))?([+-]\d{2}:?\d{2})?$"
)


def iter_source_roots(root_dir: Path, is_default_root: bool) -> list[Path]:
    """Return ordered, deduplicated source root directories to scan."""
    candidates: list[Path] = [root_dir]
    if is_default_root:
        gemini_parent = root_dir.parent
        candidates.extend(gemini_parent / name for name in SIBLING_DIR_NAMES)

    roots: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        try:
            key = os.path.normcase(str(path.resolve()))
        except OSError:
            key = os.path.normcase(str(path))
        if key not in seen:
            seen.add(key)
            roots.append(path)
    return roots


def _extract_first_uri_string(raw_uris: str | None) -> str:
    if not raw_uris:
        return ""
    try:
        parsed = json.loads(raw_uris)
    except (json.JSONDecodeError, TypeError, ValueError):
        return ""
    candidates = [parsed] if isinstance(parsed, str) else (parsed if isinstance(parsed, list) else [])
    for item in candidates:
        if isinstance(item, str) and item.strip():
            return item.strip()
    return ""


def _strip_file_uri_scheme(uri: str) -> str:
    if uri.startswith("file:///"):
        rest = uri[8:]
        return rest if WIN_DRIVE_URI_RE.match(rest) else "/" + rest
    if uri.startswith("file://"):
        rest = uri[7:]
        return rest if WIN_DRIVE_URI_RE.match(rest) else "//" + rest.lstrip("/")
    return uri


def parse_workspace(raw_uris: str | None) -> tuple[str, str]:
    """Parse workspace_uris JSON string into (workspace_label, workspace_path)."""
    uri = _extract_first_uri_string(raw_uris)
    if not uri:
        return NO_WORKSPACE_LABEL, ""

    unquoted = urllib.parse.unquote(_strip_file_uri_scheme(uri)).strip().replace("\\", "/")
    if not unquoted:
        return NO_WORKSPACE_LABEL, ""

    if len(unquoted) >= 2 and unquoted[1] == ":" and unquoted[0].isalpha():
        unquoted = unquoted[0].upper() + unquoted[1:]

    is_win_root = len(unquoted) == 3 and unquoted[1:] == ":/"
    if len(unquoted) > 1 and not is_win_root:
        unquoted = unquoted.rstrip("/")
    if not unquoted:
        return NO_WORKSPACE_LABEL, ""

    if unquoted == "/":
        label = "/"
    elif len(unquoted) in (2, 3) and unquoted[1] == ":" and unquoted.rstrip("/") == unquoted[:2]:
        label = unquoted[:2]
    else:
        label = unquoted.rsplit("/", 1)[-1] or unquoted
    return label, unquoted


def _canonical_ws_path_key(raw_path: str) -> str:
    """Normalize a workspace path for collision comparison (case-insensitive on Windows paths)."""
    if len(raw_path) >= 2 and raw_path[1] == ":" and raw_path[0].isalpha():
        return raw_path.lower()
    return raw_path


def _trailing_path_label(raw_path: str, depth: int) -> str:
    parts = [p for p in raw_path.split("/") if p]
    if not parts or depth >= len(parts):
        return raw_path
    return "/".join(parts[-depth:])


def _resolve_colliding_group(canon_to_raw: dict[str, str]) -> dict[str, str]:
    items = list(canon_to_raw.items())
    max_segs = max(len([p for p in raw.split("/") if p]) for _, raw in items)
    for depth in range(2, max_segs + 2):
        tentative = {canon: _trailing_path_label(raw, depth) for canon, raw in items}
        if len(set(tentative.values())) == len(tentative):
            return tentative
    return {canon: raw for canon, raw in items}


def disambiguate_workspace_labels(metadata: dict[str, dict[str, Any]]) -> None:
    """Include parent path segments ONLY when distinct workspace roots share the same leaf name."""
    by_label: dict[str, dict[str, str]] = defaultdict(dict)
    for entry in metadata.values():
        ws = str(entry.get("workspace") or NO_WORKSPACE_LABEL)
        ws_path = str(entry.get("workspace_path") or "").strip()
        if ws == NO_WORKSPACE_LABEL or not ws_path:
            continue
        canon = _canonical_ws_path_key(ws_path)
        by_label[ws].setdefault(canon, ws_path)

    relabelled: dict[str, str] = {}
    for canon_to_raw in by_label.values():
        if len(canon_to_raw) > 1:
            relabelled.update(_resolve_colliding_group(canon_to_raw))

    if not relabelled:
        return
    for entry in metadata.values():
        ws_path = str(entry.get("workspace_path") or "").strip()
        if ws_path:
            new_lbl = relabelled.get(_canonical_ws_path_key(ws_path))
            if new_lbl:
                entry["workspace"] = new_lbl


def _normalize_iso_for_py39(raw: str) -> str:
    """Normalize RFC3339Nano fractional seconds, `Z`/`z`, and `+HHMM` offsets for Python 3.9+."""
    text = raw.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    m = _ISO_PY39_RE.match(text)
    if not m:
        return text
    date_part, time_part, frac, offset = m.groups()
    frac_norm = ""
    if frac:
        frac_norm = f".{frac}" if len(frac) in (3, 6) else f".{(frac + '000000')[:6]}"
    off_norm = offset or ""
    if len(off_norm) == 5 and ":" not in off_norm:
        off_norm = f"{off_norm[:3]}:{off_norm[3:]}"
    return f"{date_part}T{time_part}{frac_norm}{off_norm}"


def parse_datetime_utc(value: Any) -> datetime | None:
    """Parse ISO-8601 / RFC3339Nano UTC timestamp string into timezone-aware datetime."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(_normalize_iso_for_py39(value))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
    except ValueError:
        return None


def _parse_iso_epoch_sec(value: Any) -> int:
    """Parse ISO-8601 datetime into valid UTC epoch seconds or 0."""
    dt = parse_datetime_utc(value)
    if dt is None:
        return 0
    ts = int(dt.timestamp())
    return ts if is_valid_record_ts(ts) else 0
