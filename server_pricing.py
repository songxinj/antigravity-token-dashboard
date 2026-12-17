"""Live USD/CNY exchange rate and public LLM API pricing fetcher for Antigravity Token Dashboard."""

from __future__ import annotations

import json
import math
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
REQUEST_HEADERS: dict[str, str] = {
    "User-Agent": "antigravity-token-dashboard/1.0",
    "Accept": "application/json",
}

FX_TIMEOUT_SEC = 6.0
PRICING_TIMEOUT_SEC = 8.0
MAX_FX_BODY_BYTES = 1 * 1024 * 1024
MAX_PRICING_BODY_BYTES = 16 * 1024 * 1024

FX_SOURCES: tuple[tuple[str, str], ...] = (
    ("ExchangeRate-API", "https://open.er-api.com/v6/latest/USD"),
    (
        "Fawaz Currency API",
        "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json",
    ),
    ("Frankfurter (ECB)", "https://api.frankfurter.dev/v1/latest?base=USD&symbols=CNY"),
)

DEFAULT_SYNC_FAMILIES: tuple[str, ...] = (
    "Gemini 4 Neon",
    "Gemini 4 Hydrogen",
    "Gemini 4 Hydrogen Tiered",
    "Gemini 4 Argon",
    "Gemini 4 Carbon",
    "Orchestrator (Neon)",
    "Orchestrator (Argon)",
    "Gemini 3.8 Flash",
    "Gemini 3.8 Flash (Tiered)",
    "Gemini 3.7 Flash",
    "Gemini 3.1 Pro",
    "Gemini Flash Worker",
    "Gemini Browser Subagent",
    "Gemini Flash (Compaction)",
    "Claude Opus 5.5",
    "Claude Sonnet 5.5",
    "Claude Opus 4.6",
    "Claude Sonnet 4.6",
    "GPT-OSS 120B",
)

_CLAUDE_VER_RE = re.compile(r"(\d+(?:\.\d+)?)")
_GEMINI_VER_TIER_RE = re.compile(r"gemini[^0-9]*(\d+(?:\.\d+)?)\s*(pro|flash)\b")
_GPT_OSS_120B_RE = re.compile(r"gpt-?oss.*120b")


def resolve_openrouter_candidates(family_name: str) -> list[str]:
    """Map a dashboard model family name to ordered candidate OpenRouter model IDs."""
    s = str(family_name or "").strip().lower()
    if not s or "context compaction" in s or "未记录模型" in s:
        return []

    if "claude" in s:
        ver_match = _CLAUDE_VER_RE.search(s)
        if "opus" in s:
            if "5.5" in s:
                return ["anthropic/claude-opus-5.5"]
            if ver_match:
                return [f"anthropic/claude-opus-{ver_match.group(1)}"]
            return ["anthropic/claude-opus-4.6"]
        if "sonnet" in s:
            if "5.5" in s:
                return ["anthropic/claude-sonnet-5.5"]
            if ver_match:
                return [f"anthropic/claude-sonnet-{ver_match.group(1)}"]
            return ["anthropic/claude-sonnet-4.6"]

    if re.search(r"\bneon\b", s):
        return ["google/gemini-4-neon"]
    if "hydrogen" in s:
        return ["google/gemini-4-hydrogen"]
    if re.search(r"\bargon\b", s):
        return ["google/gemini-4-argon"]
    if re.search(r"\bcarbon\b", s):
        return ["google/gemini-4-carbon"]

    if "gemini" in s and "3.8" in s and re.search(r"\bflash\b", s):
        return ["google/gemini-3.8-flash"]
    if "gemini" in s and "3.7" in s and re.search(r"\bflash\b", s):
        return ["google/gemini-3.7-flash"]
    if (
        "browser subagent" in s
        or "gemini flash worker" in s
        or "gemini flash (compaction)" in s
    ):
        return ["google/gemini-3.7-flash", "google/gemini-3.8-flash"]
    if "gemini" in s and "3.1" in s and re.search(r"\bpro\b", s):
        return ["google/gemini-3.1-pro", "google/gemini-3.1-pro-preview"]

    gm = _GEMINI_VER_TIER_RE.search(s)
    if gm:
        ver, tier = gm.group(1), gm.group(2)
        return [f"google/gemini-{ver}-{tier}", f"google/gemini-{ver}-{tier}-preview"]

    if _GPT_OSS_120B_RE.search(s):
        return ["openai/gpt-oss-120b"]

    return []


def _read_json_url(
    url: str,
    *,
    opener: Any | None,
    timeout: float,
    max_bytes: int,
) -> Any:
    req = urllib.request.Request(url, headers=REQUEST_HEADERS)
    open_fn = opener if callable(opener) else urllib.request.urlopen
    with open_fn(req, timeout=timeout) as resp:
        raw = resp.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"响应体超过 {max_bytes} 字节上限")
    return json.loads(raw.decode("utf-8"))


def _format_fx_date(source_name: str, payload: dict[str, Any]) -> str:
    if source_name == "ExchangeRate-API":
        raw_dt = payload.get("time_last_update_utc")
        if isinstance(raw_dt, str) and raw_dt.strip():
            try:
                return parsedate_to_datetime(raw_dt.strip()).strftime("%Y-%m-%d")
            except Exception:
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
) -> dict[str, Any]:
    """Fetch latest USD->CNY rate across prioritized fallback sources."""
    errors: list[str] = []
    for source_name, url in FX_SOURCES:
        try:
            payload = _read_json_url(
                url, opener=opener, timeout=timeout, max_bytes=MAX_FX_BODY_BYTES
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
            errors.append(f"{source_name}: {exc}")
    raise RuntimeError("汇率源全部不可用 (" + "; ".join(errors) + ")")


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
    if per_1m >= 100000:
        return None
    return per_1m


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
    return {
        "input": inp,
        "cache": cch,
        "output": out,
        "remote_id": model_id,
    }


def fetch_live_model_prices(
    families: list[str] | None = None,
    *,
    opener: Any | None = None,
    timeout: float = PRICING_TIMEOUT_SEC,
) -> dict[str, Any]:
    """Fetch public OpenRouter model catalog and map prices for requested model families."""
    target_families: list[str] = []
    seen_families: set[str] = set()
    raw_list = families if families else list(DEFAULT_SYNC_FAMILIES)
    for fam in raw_list:
        if not isinstance(fam, str):
            continue
        cleaned = fam.strip()
        if cleaned and cleaned not in seen_families:
            seen_families.add(cleaned)
            target_families.append(cleaned)

    payload = _read_json_url(
        OPENROUTER_MODELS_URL,
        opener=opener,
        timeout=timeout,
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


def sync_live_pricing(
    families: list[str] | None = None,
    *,
    opener: Any | None = None,
) -> dict[str, Any]:
    """Concurrently fetch live USD/CNY rate and public model prices; allow partial success."""
    fx_res: dict[str, Any] | None = None
    price_res: dict[str, Any] | None = None
    warnings: list[str] = []

    with ThreadPoolExecutor(max_workers=2) as pool:
        fx_fut = pool.submit(fetch_live_fx_rate, opener=opener)
        price_fut = pool.submit(fetch_live_model_prices, families, opener=opener)

        try:
            fx_res = fx_fut.result()
        except Exception as exc:
            warnings.append(f"汇率同步失败: {exc}")

        try:
            price_res = price_fut.result()
        except Exception as exc:
            warnings.append(f"模型单价同步失败: {exc}")

    if fx_res is None and price_res is None:
        return {
            "ok": False,
            "error": "实时同步失败：汇率与模型单价源均不可达",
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
