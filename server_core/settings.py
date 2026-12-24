"""Atomic local settings persistence (`data/settings.json`) for Antigravity Token Dashboard.

Persists user pricing overrides, currency, FX rate, auto-pricing-sync preference, and UI
preferences on disk so settings survive port changes, browser switches, or cache clears.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any

SETTINGS_FILENAME = "settings.json"
MAX_MODEL_ENTRIES = 200
MAX_KEY_LEN = 160
MAX_STR_LEN = 160
ALLOWED_CURRENCIES = frozenset(("USD", "CNY"))
ALLOWED_THEMES = frozenset(("dark", "light"))
ALLOWED_PAGE_SIZES = frozenset((10, 20, 50, 100))
ALLOWED_AUTO_SYNC_SECS = frozenset((0, 30, 60, 300, 900, 1800))

_SETTINGS_LOCK = threading.Lock()


def _log_settings_warning(message: str) -> None:
    if sys.stderr is None:
        return
    try:
        print(f"[settings] {message}", file=sys.stderr)
    except OSError:
        pass


def _clean_str(val: Any, max_len: int = MAX_STR_LEN) -> str:
    if not isinstance(val, str):
        return ""
    return val.strip()[:max_len]


def _clean_price(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    num = float(val)
    if not math.isfinite(num) or num < 0.0 or num >= 100000.0:
        return None
    return round(num, 6)


def _clean_rate(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    num = float(val)
    if not math.isfinite(num) or num <= 0.0 or num >= 10000.0:
        return None
    return round(num, 4)


def _sanitize_model_price_map(raw_map: Any, *, include_remote_id: bool) -> dict[str, dict[str, Any]]:
    if not isinstance(raw_map, dict):
        return {}
    cleaned: dict[str, dict[str, Any]] = {}
    for raw_key, item in raw_map.items():
        if len(cleaned) >= MAX_MODEL_ENTRIES:
            break
        key = _clean_str(raw_key, MAX_KEY_LEN)
        if not key or not isinstance(item, dict):
            continue
        inp = _clean_price(item.get("input"))
        cch = _clean_price(item.get("cache"))
        out = _clean_price(item.get("output"))
        if inp is None or cch is None or out is None:
            continue
        entry: dict[str, Any] = {"input": inp, "cache": cch, "output": out}
        if include_remote_id:
            entry["remoteId"] = _clean_str(item.get("remoteId") or item.get("remote_id"), MAX_STR_LEN)
        cleaned[key] = entry
    return cleaned


def _sanitize_live_pricing(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    models = _sanitize_model_price_map(raw.get("models"), include_remote_id=True)
    rate = _clean_rate(raw.get("rate"))
    if rate is None and not models:
        return None
    return {
        "syncedAt": _clean_str(raw.get("syncedAt") or raw.get("synced_at"), 64),
        "rate": rate,
        "rateSource": _clean_str(raw.get("rateSource") or raw.get("rate_source"), 80),
        "rateDate": _clean_str(raw.get("rateDate") or raw.get("rate_date"), 32),
        "priceSource": _clean_str(raw.get("priceSource") or raw.get("price_source"), 80),
        "models": models,
    }


def _sanitize_pricing(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    currency = _clean_str(raw.get("currency"), 8).upper()
    if currency in ALLOWED_CURRENCIES:
        out["currency"] = currency
    rate = _clean_rate(raw.get("rate"))
    if rate is not None:
        out["rate"] = rate
    if isinstance(raw.get("autoSync"), bool):
        out["autoSync"] = raw["autoSync"]
    if "overrides" in raw and isinstance(raw["overrides"], dict):
        out["overrides"] = _sanitize_model_price_map(raw["overrides"], include_remote_id=False)
    if "live" in raw:
        out["live"] = _sanitize_live_pricing(raw.get("live"))
    return out


def _sanitize_ui(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    theme = _clean_str(raw.get("theme"), 16).lower()
    if theme in ALLOWED_THEMES:
        out["theme"] = theme
    page_size = raw.get("pageSize")
    if isinstance(page_size, int) and not isinstance(page_size, bool) and page_size in ALLOWED_PAGE_SIZES:
        out["pageSize"] = page_size
    auto_sec = raw.get("autoSyncSec")
    if isinstance(auto_sec, int) and not isinstance(auto_sec, bool) and auto_sec in ALLOWED_AUTO_SYNC_SECS:
        out["autoSyncSec"] = auto_sec
    return out


def sanitize_settings_payload(raw: Any) -> dict[str, Any]:
    """Validate and whitelist-filter a settings JSON payload."""
    if not isinstance(raw, dict):
        raise ValueError("设置数据必须是 JSON 对象")
    result: dict[str, Any] = {}
    if "pricing" in raw:
        if not isinstance(raw["pricing"], dict):
            raise ValueError("pricing 字段无效")
        result["pricing"] = _sanitize_pricing(raw["pricing"])
    if "ui" in raw:
        if not isinstance(raw["ui"], dict):
            raise ValueError("ui 字段无效")
        result["ui"] = _sanitize_ui(raw["ui"])
    return result


def _replace_atomic(src: Path, dst: Path, max_attempts: int = 6) -> None:
    delay = 0.03
    for attempt in range(max_attempts):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            is_transient = isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (5, 32, 33)
            if not is_transient or attempt >= max_attempts - 1:
                raise
            time.sleep(delay)
            delay = min(delay * 1.5, 0.3)


def _backup_corrupt_settings(target: Path) -> None:
    backup = target.with_name(f"{target.name}.corrupt.{int(time.time())}.bak")
    try:
        shutil.copy2(target, backup)
        _log_settings_warning(f"已备份损坏的配置文件至 {backup.name}")
    except OSError as exc:
        _log_settings_warning(f"备份损坏配置文件失败 ({target.name}): {exc}")


def _load_existing_locked(target: Path, *, backup_on_corrupt: bool) -> tuple[bool, dict[str, Any]]:
    if not target.is_file():
        return False, {}
    try:
        loaded = json.loads(target.read_text(encoding="utf-8"))
        return True, sanitize_settings_payload(loaded)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        _log_settings_warning(f"读取 {target.name} 发现格式损坏，已回退默认配置: {exc}")
        if backup_on_corrupt:
            _backup_corrupt_settings(target)
        return False, {}
    except OSError as exc:
        _log_settings_warning(f"读取 {target.name} 失败: {exc}")
        return False, {}


def read_settings(out_dir: Path) -> tuple[bool, dict[str, Any]]:
    """Read sanitized `settings.json` from `out_dir`; return `(exists, settings_dict)`."""
    path = (out_dir / SETTINGS_FILENAME).resolve()
    with _SETTINGS_LOCK:
        return _load_existing_locked(path, backup_on_corrupt=False)


def _write_settings_atomic(target: Path, encoded: str) -> None:
    tmp = target.parent / f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(encoded)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        _replace_atomic(tmp, target)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def save_settings(out_dir: Path, patch: dict[str, Any]) -> dict[str, Any]:
    """Merge validated `patch` into `out_dir/settings.json` atomically and return full settings."""
    clean_patch = sanitize_settings_payload(patch)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = (out_dir / SETTINGS_FILENAME).resolve()

    with _SETTINGS_LOCK:
        _, existing = _load_existing_locked(target, backup_on_corrupt=True)
        merged: dict[str, Any] = dict(existing)
        for section in ("pricing", "ui"):
            if section in clean_patch:
                cur_sec = dict(existing.get(section) or {})
                cur_sec.update(clean_patch[section])
                merged[section] = cur_sec

        encoded = json.dumps(merged, ensure_ascii=False, indent=2) + "\n"
        _write_settings_atomic(target, encoded)
        return merged
