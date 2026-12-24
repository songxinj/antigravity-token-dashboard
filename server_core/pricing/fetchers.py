"""Live USD/CNY exchange rate and OpenRouter pricing fetchers with bounded wall-clock budgets."""

from __future__ import annotations

import json
import math
import socket
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any

from server_core.pricing.catalog import (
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
        if "字节上限" in msg or "格式无效" in msg or "缺少有效" in msg or "禁止访问" in msg or "仅允许" in msg:
            return msg.split(":", 1)[0]
        return "响应数据校验未通过"
    return "上游服务不可达或网络连接异常"


def _format_fx_date(source_name: str, payload: dict[str, Any]) -> str:
    if source_name == "ExchangeRate-API":
        raw_dt = payload.get("time_last_update_utc")
        if isinstance(raw_dt, str) and raw_dt.strip():
            try:
                return parsedate_to_datetime(raw_dt.strip()).strftime("%Y-%m-%d")
            except (TypeError, ValueError):
                return raw_dt.strip()[:10]
        return ""
    raw_date = payload.get("date")
    return str(raw_date).strip()[:10] if isinstance(raw_date, str) else ""


def _extract_fx_rate(source_name: str, payload: Any) -> float | None:
    if not isinstance(payload, dict):
        return None
    if source_name == "Fawaz Currency API":
        usd_map = payload.get("usd")
        val = usd_map.get("cny") if isinstance(usd_map, dict) else None
    else:
        rates_map = payload.get("rates")
        val = rates_map.get("CNY") if isinstance(rates_map, dict) else None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    rate = float(val)
    if not math.isfinite(rate) or rate <= 0 or rate >= 10000:
        return None
    return round(rate, 4)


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
    for source_name, url in snap.fx_sources:
        remaining = deadline - time.monotonic()
        if remaining <= 0.05:
            reasons.append(f"{source_name}: 超过汇率同步总预算")
            break
        try:
            payload = read_json_url(
                url,
                opener=opener,
                timeout=min(float(timeout), remaining),
                wall_budget=remaining,
                max_bytes=MAX_FX_BODY_BYTES,
            )
            rate = _extract_fx_rate(source_name, payload)
            if rate is None:
                raise ValueError("缺少有效的 CNY 汇率数值")
            return {
                "rate": rate,
                "source": source_name,
                "date": _format_fx_date(source_name, payload),
            }
        except Exception as exc:
            log_pricing_warning(f"汇率源 {source_name} 拉取失败: {exc!r}")
            reasons.append(f"{source_name}: {_classify_upstream_failure(exc)}")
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
    return {"input": inp, "cache": cch, "output": out, "remote_id": model_id}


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
    """Fetch public OpenRouter model catalog and map prices within a strict wall-clock budget."""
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

    catalog: dict[str, dict[str, Any]] = {}
    for item in items:
        parsed = _parse_openrouter_pricing(item)
        if parsed is not None:
            catalog[parsed["remote_id"]] = parsed

    prices: dict[str, dict[str, Any]] = {}
    for fam in target_families:
        for cand_id in resolve_openrouter_candidates(fam):
            hit = catalog.get(cand_id)
            if hit is not None:
                prices[fam] = dict(hit)
                break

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


def sync_live_pricing(
    families: list[str] | None = None,
    *,
    opener: Any | None = None,
    total_budget: float = SYNC_TOTAL_BUDGET_SEC,
) -> dict[str, Any]:
    """Concurrently fetch live USD/CNY rate and public model prices without blocking on hung streams."""
    budget = max(0.05, float(total_budget))
    deadline = time.monotonic() + budget
    warnings: list[str] = []

    pool = ThreadPoolExecutor(max_workers=2)
    try:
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
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    if fx_res is None and price_res is None:
        return {
            "ok": False,
            "error": "实时同步失败：汇率与模型单价源均不可达或超时",
            "warnings": warnings,
        }

    synced_at = datetime.now().astimezone().isoformat(timespec="seconds")
    return {
        "ok": True,
        "synced_at": synced_at,
        "rate": fx_res["rate"] if fx_res is not None else None,
        "rate_source": fx_res["source"] if fx_res is not None else "",
        "rate_date": fx_res["date"] if fx_res is not None else "",
        "price_source": price_res["source"] if price_res is not None else "",
        "prices": price_res["prices"] if price_res is not None else {},
        "matched_count": int(price_res["matched_count"]) if price_res is not None else 0,
        "warnings": warnings,
    }
