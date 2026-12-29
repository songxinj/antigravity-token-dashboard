"""Live USD/CNY exchange rate and OpenRouter pricing fetchers with bounded wall-clock budgets."""

from __future__ import annotations

import atexit
import json
import math
import re
import socket
import threading
import time
import urllib.error
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any, NamedTuple

from server_core.pricing.catalog import (
    FxSourceSpec,
    _strip_pricing_tier_suffixes,
    get_catalog_snapshot,
    log_pricing_warning,
    resolve_openrouter_candidates,
)
from server_core.pricing.http_client import read_json_url

FX_TIMEOUT_SEC = 4.0
FX_TOTAL_BUDGET_SEC = 10.0
PRICING_TIMEOUT_SEC = 8.0
PRICING_TOTAL_BUDGET_SEC = 10.0
SYNC_TOTAL_BUDGET_SEC = 12.0

MAX_FX_BODY_BYTES = 1 * 1024 * 1024
MAX_PRICING_BODY_BYTES = 16 * 1024 * 1024
MAX_PRICING_POOL_WORKERS = 4
_VARIANT_ID_SUFFIXES = (":batch", ":free", ":extended", ":nitro", ":floor")
_VENDOR_PREFIX_RE = re.compile(r"^[^:]{1,32}:\s*")
_VERSION_TOKEN_RE = re.compile(r"(?:^|\s)\d+(?:\.\d+)?(?=\s|$)")

_POOL_LOCK = threading.Lock()
_PRICING_POOL: ThreadPoolExecutor | None = None


def _get_pricing_pool() -> ThreadPoolExecutor:
    """Return a bounded module-level executor so hung DNS lookups never leak unbounded threads."""
    global _PRICING_POOL
    with _POOL_LOCK:
        if _PRICING_POOL is None:
            _PRICING_POOL = ThreadPoolExecutor(max_workers=MAX_PRICING_POOL_WORKERS, thread_name_prefix="pricing-sync")
            atexit.register(_PRICING_POOL.shutdown, wait=False)
        return _PRICING_POOL


class _FxFormatStrategy(NamedTuple):
    rate_path: tuple[str, str]
    date_parser: Callable[[dict[str, Any]], str]


def _parse_rfc2822_date(payload: dict[str, Any]) -> str:
    raw_dt = payload.get("time_last_update_utc")
    if not isinstance(raw_dt, str) or not raw_dt.strip():
        return ""
    try:
        return parsedate_to_datetime(raw_dt.strip()).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return raw_dt.strip()[:10]


def _parse_iso_date(payload: dict[str, Any]) -> str:
    raw_date = payload.get("date")
    return str(raw_date).strip()[:10] if isinstance(raw_date, str) else ""


FX_FORMAT_STRATEGIES: dict[str, _FxFormatStrategy] = {
    "er_api": _FxFormatStrategy(("rates", "CNY"), _parse_rfc2822_date),
    "fawaz": _FxFormatStrategy(("usd", "cny"), _parse_iso_date),
    "frankfurter": _FxFormatStrategy(("rates", "CNY"), _parse_iso_date),
}


def _classify_upstream_failure(exc: BaseException) -> str:
    if isinstance(exc, (TimeoutError, socket.timeout, FutureTimeoutError)):
        return "请求超时"
    if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, (TimeoutError, socket.timeout)):
        return "请求超时"
    if isinstance(exc, urllib.error.HTTPError):
        return f"上游返回 HTTP {exc.code}"
    if isinstance(exc, json.JSONDecodeError):
        return "响应 JSON 格式无效"
    if isinstance(exc, ValueError):
        msg = str(exc)
        if any(tok in msg for tok in ("字节上限", "格式无效", "缺少有效", "禁止访问", "仅允许", "不支持的 HTTPS 代理协议")):
            return msg.split(":", 1)[0]
        return "响应数据校验未通过"
    return "上游服务不可达或网络连接异常"


def _resolve_fx_strategy(fmt_or_name: str) -> _FxFormatStrategy:
    key = fmt_or_name.strip().lower()
    if key in FX_FORMAT_STRATEGIES:
        return FX_FORMAT_STRATEGIES[key]
    if "fawaz" in key:
        return FX_FORMAT_STRATEGIES["fawaz"]
    if "exchangerate" in key or "er-api" in key:
        return FX_FORMAT_STRATEGIES["er_api"]
    return FX_FORMAT_STRATEGIES["frankfurter"]


def _format_fx_date(fmt_or_name: str, payload: dict[str, Any]) -> str:
    return _resolve_fx_strategy(fmt_or_name).date_parser(payload)


def _extract_fx_rate(fmt_or_name: str, payload: Any) -> float | None:
    if not isinstance(payload, dict):
        return None
    outer_key, inner_key = _resolve_fx_strategy(fmt_or_name).rate_path
    nested = payload.get(outer_key)
    val = nested.get(inner_key) if isinstance(nested, dict) else None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    rate = float(val)
    if not math.isfinite(rate) or rate <= 0 or rate >= 10000:
        return None
    return round(rate, 4)


def _iter_fx_specs(snap: Any) -> tuple[FxSourceSpec, ...]:
    specs = getattr(snap, "fx_source_specs", None)
    if specs:
        return specs
    return tuple(FxSourceSpec(name, url, "") for name, url in snap.fx_sources)


def fetch_live_fx_rate(
    *,
    opener: Any | None = None,
    timeout: float = FX_TIMEOUT_SEC,
    total_budget: float = FX_TOTAL_BUDGET_SEC,
) -> dict[str, Any]:
    """Fetch latest USD->CNY rate across fallback sources within a strict wall-clock budget."""
    snap = get_catalog_snapshot()
    reasons: list[str] = []
    deadline = time.monotonic() + max(0.05, float(total_budget))
    for spec in _iter_fx_specs(snap):
        remaining = deadline - time.monotonic()
        if remaining <= 0.05:
            reasons.append(f"{spec.name}: 超过汇率同步总预算")
            break
        try:
            payload = read_json_url(
                spec.url,
                opener=opener,
                timeout=min(float(timeout), remaining),
                wall_budget=remaining,
                max_bytes=MAX_FX_BODY_BYTES,
            )
            strategy_key = spec.fmt or spec.name
            rate = _extract_fx_rate(strategy_key, payload)
            if rate is None:
                raise ValueError("缺少有效的 CNY 汇率数值")
            return {
                "rate": rate,
                "source": spec.name,
                "date": _format_fx_date(strategy_key, payload),
            }
        except Exception as exc:
            log_pricing_warning(f"汇率源 {spec.name} 拉取失败: {exc!r}")
            reasons.append(f"{spec.name}: {_classify_upstream_failure(exc)}")
    raise RuntimeError("汇率源全部不可用 (" + "; ".join(reasons) + ")")


def _parse_per_1m_price(raw_val: Any) -> float | None:
    if raw_val is None or isinstance(raw_val, bool):
        return None
    try:
        per_tok = float(raw_val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(per_tok) or per_tok < 0:
        return None
    per_1m = round(per_tok * 1_000_000.0, 6)
    return per_1m if per_1m < 100000 else None


def _normalize_display_name(raw_name: str) -> str:
    """Strip leading `Vendor: ` prefix, strip pricing tiers, and normalize spacing/case for L3."""
    stripped = _VENDOR_PREFIX_RE.sub("", str(raw_name or "").strip())
    return _strip_pricing_tier_suffixes(stripped).lower()


def _strip_version_tokens(norm_name: str) -> str:
    """Collapse standalone version tokens (e.g. `gemini 4 helium` -> `gemini helium`) for L3 equivalence."""
    collapsed = " ".join(_VERSION_TOKEN_RE.sub(" ", norm_name).split())
    return collapsed if " " in collapsed else ""


def _is_variant_model_id(model_id: str) -> bool:
    low = model_id.lower()
    return any(low.endswith(sfx) for sfx in _VARIANT_ID_SUFFIXES)


def _parse_openrouter_pricing(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    model_id = str(item.get("id") or "").strip()
    pricing = item.get("pricing")
    if not model_id or not isinstance(pricing, dict):
        return None
    inp = _parse_per_1m_price(pricing.get("prompt"))
    out = _parse_per_1m_price(pricing.get("completion"))
    if inp is None or out is None:
        return None
    cch = _parse_per_1m_price(pricing.get("input_cache_read"))
    if cch is None:
        cch = round(inp * 0.1, 6)
    entry: dict[str, Any] = {"input": inp, "cache": cch, "output": out, "remote_id": model_id}
    raw_name = item.get("name")
    if isinstance(raw_name, str) and raw_name.strip():
        entry["name"] = raw_name.strip()
    return entry


def _public_price_entry(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "input": entry["input"],
        "cache": entry["cache"],
        "output": entry["output"],
        "remote_id": entry["remote_id"],
    }


def _index_openrouter_catalog(
    items: list[Any],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    catalog: dict[str, dict[str, Any]] = {}
    by_display_name: dict[str, dict[str, Any]] = {}
    by_versionless: dict[str, dict[str, Any]] = {}
    for item in items:
        parsed = _parse_openrouter_pricing(item)
        if parsed is None:
            continue
        remote_id = parsed["remote_id"]
        catalog[remote_id] = parsed
        raw_name = parsed.get("name")
        if not raw_name or _is_variant_model_id(remote_id):
            continue
        norm_name = _normalize_display_name(raw_name)
        if norm_name and norm_name not in by_display_name:
            by_display_name[norm_name] = parsed
        verless = _strip_version_tokens(norm_name)
        if verless and verless not in by_versionless:
            by_versionless[verless] = parsed
    return catalog, by_display_name, by_versionless


def _match_family_price(
    fam: str,
    catalog: dict[str, dict[str, Any]],
    by_display_name: dict[str, dict[str, Any]],
    by_versionless: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    stripped_fam = _strip_pricing_tier_suffixes(fam)
    low_fam = stripped_fam.lower()
    if not low_fam or "context compaction" in low_fam or "未记录模型" in low_fam:
        return None
    for cand_id in resolve_openrouter_candidates(stripped_fam):
        hit = catalog.get(cand_id)
        if hit is not None:
            return _public_price_entry(hit)
    norm_fam = _normalize_display_name(stripped_fam)
    l3_hit = by_display_name.get(norm_fam) or by_versionless.get(_strip_version_tokens(norm_fam))
    return _public_price_entry(l3_hit) if l3_hit is not None else None


def _normalize_target_families(families: list[str] | None, defaults: tuple[str, ...]) -> list[str]:
    raw_list = families if families else list(defaults)
    target: list[str] = []
    seen: set[str] = set()
    for fam in raw_list:
        if not isinstance(fam, str):
            continue
        cleaned = fam.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            target.append(cleaned)
    return target


def fetch_live_model_prices(
    families: list[str] | None = None,
    *,
    opener: Any | None = None,
    timeout: float = PRICING_TIMEOUT_SEC,
    total_budget: float = PRICING_TOTAL_BUDGET_SEC,
) -> dict[str, Any]:
    """Fetch public OpenRouter model catalog and map prices (L1 rules + L2 codename + L3 display name)."""
    snap = get_catalog_snapshot()
    target_families = _normalize_target_families(families, snap.default_families)
    eff_budget = max(0.05, float(total_budget))

    payload = read_json_url(
        snap.openrouter_url,
        opener=opener,
        timeout=min(float(timeout), eff_budget),
        wall_budget=eff_budget,
        max_bytes=MAX_PRICING_BODY_BYTES,
    )
    items = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise ValueError("OpenRouter 模型列表格式无效")

    catalog, by_display_name, by_versionless = _index_openrouter_catalog(items)
    prices: dict[str, dict[str, Any]] = {}
    for fam in target_families:
        matched = _match_family_price(fam, catalog, by_display_name, by_versionless)
        if matched is not None:
            prices[fam] = matched

    return {
        "source": "OpenRouter",
        "prices": prices,
        "matched_count": len(prices),
        "total_families": len(target_families),
    }


def _await_pricing_future(fut: Any, deadline: float, label: str, warnings: list[str]) -> dict[str, Any] | None:
    remaining = max(0.01, deadline - time.monotonic())
    try:
        return fut.result(timeout=remaining)
    except FutureTimeoutError as exc:
        fut.cancel()
        log_pricing_warning(f"{label}超出同步总预算: {exc!r}")
        warnings.append(f"{label}: 请求超时")
    except RuntimeError as exc:
        # fetch_live_fx_rate already sanitized per-source reasons inside RuntimeError
        warnings.append(f"{label}: {exc}")
    except Exception as exc:
        log_pricing_warning(f"{label}异常: {exc!r}")
        warnings.append(f"{label}: {_classify_upstream_failure(exc)}")
    return None


def _build_sync_payload(
    fx_res: dict[str, Any] | None,
    price_res: dict[str, Any] | None,
    warnings: list[str],
) -> dict[str, Any]:
    if fx_res is None and price_res is None:
        return {
            "ok": False,
            "error": "实时同步失败：汇率与模型单价源均不可达或超时",
            "warnings": warnings,
        }
    return {
        "ok": True,
        "synced_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "rate": fx_res["rate"] if fx_res is not None else None,
        "rate_source": fx_res["source"] if fx_res is not None else "",
        "rate_date": fx_res["date"] if fx_res is not None else "",
        "price_source": price_res["source"] if price_res is not None else "",
        "prices": price_res["prices"] if price_res is not None else {},
        "matched_count": int(price_res["matched_count"]) if price_res is not None else 0,
        "warnings": warnings,
    }


def sync_live_pricing(
    families: list[str] | None = None,
    *,
    opener: Any | None = None,
    total_budget: float = SYNC_TOTAL_BUDGET_SEC,
) -> dict[str, Any]:
    """Concurrently fetch live USD/CNY rate and public model prices on a bounded shared executor."""
    budget = max(0.05, float(total_budget))
    deadline = time.monotonic() + budget
    warnings: list[str] = []

    pool = _get_pricing_pool()
    fx_fut = pool.submit(
        fetch_live_fx_rate,
        opener=opener,
        timeout=min(FX_TIMEOUT_SEC, budget),
        total_budget=min(FX_TOTAL_BUDGET_SEC, budget),
    )
    price_fut = pool.submit(
        fetch_live_model_prices,
        families,
        opener=opener,
        timeout=min(PRICING_TIMEOUT_SEC, budget),
        total_budget=min(PRICING_TOTAL_BUDGET_SEC, budget),
    )
    fx_res = _await_pricing_future(fx_fut, deadline, "汇率同步失败", warnings)
    price_res = _await_pricing_future(price_fut, deadline, "模型单价同步失败", warnings)
    return _build_sync_payload(fx_res, price_res, warnings)
