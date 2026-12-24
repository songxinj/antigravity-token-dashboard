"""Dynamic `pricing-catalog.js` loader (`mtime_ns`-cached) and OpenRouter candidate resolver."""

from __future__ import annotations

import json
import re
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from server_core.cache import file_stat_sig

CATALOG_PATH = Path(__file__).resolve().parent.parent.parent / "assets" / "app" / "pricing-catalog.js"
_CATALOG_START_MARKER = "/*PRICING_CATALOG_JSON_START*/"
_CATALOG_END_MARKER = "/*PRICING_CATALOG_JSON_END*/"

FALLBACK_OPENROUTER_URL = "https://openrouter.ai/api/v1/models"
FALLBACK_FX_SOURCES: tuple[tuple[str, str], ...] = (
    ("ExchangeRate-API", "https://open.er-api.com/v6/latest/USD"),
    (
        "Fawaz Currency API",
        "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json",
    ),
    ("Frankfurter (ECB)", "https://api.frankfurter.dev/v1/latest?base=USD&symbols=CNY"),
)
FALLBACK_SYNC_FAMILIES: tuple[str, ...] = (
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

CompiledRule = tuple[tuple[re.Pattern[str], ...], tuple[re.Pattern[str], ...], tuple[str, ...]]

_CLAUDE_VER_RE = re.compile(r"(\d+(?:\.\d+)?)")
_GEMINI_VER_TIER_RE = re.compile(r"gemini[^0-9]*(\d+(?:\.\d+)?)\s*(pro|flash)\b")
_GPT_OSS_120B_RE = re.compile(r"gpt-?oss.*120b")

_FALLBACK_KEYWORD_RULES: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (re.compile(r"\bneon\b"), ("google/gemini-4-neon",)),
    (re.compile(r"hydrogen"), ("google/gemini-4-hydrogen",)),
    (re.compile(r"\bargon\b"), ("google/gemini-4-argon",)),
    (re.compile(r"\bcarbon\b"), ("google/gemini-4-carbon",)),
    (re.compile(r"gemini.*3\.8.*\bflash\b"), ("google/gemini-3.8-flash",)),
    (re.compile(r"gemini.*3\.7.*\bflash\b"), ("google/gemini-3.7-flash",)),
    (
        re.compile(r"browser subagent|gemini flash worker|gemini flash \(compaction\)"),
        ("google/gemini-3.7-flash", "google/gemini-3.8-flash"),
    ),
    (re.compile(r"gemini.*3\.1.*\bpro\b"), ("google/gemini-3.1-pro", "google/gemini-3.1-pro-preview")),
    (_GPT_OSS_120B_RE, ("openai/gpt-oss-120b",)),
)


class CatalogSnapshot(NamedTuple):
    sig: tuple[int, int] | None
    raw_catalog: dict[str, Any]
    openrouter_url: str
    fx_sources: tuple[tuple[str, str], ...]
    default_families: tuple[str, ...]
    rules: tuple[CompiledRule, ...]


_CATALOG_LOCK = threading.Lock()
_CACHED_SNAPSHOT: CatalogSnapshot | None = None


def log_pricing_warning(message: str) -> None:
    if sys.stderr is None:
        return
    text = f"[pricing] {message}"
    try:
        print(text, file=sys.stderr)
    except UnicodeEncodeError:
        enc = getattr(sys.stderr, "encoding", None) or "ascii"
        try:
            print(text.encode(enc, errors="replace").decode(enc, errors="replace"), file=sys.stderr)
        except OSError:
            pass
    except OSError:
        pass


def _parse_catalog_file(path: Path) -> dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8")
        start = raw.index(_CATALOG_START_MARKER) + len(_CATALOG_START_MARKER)
        end = raw.index(_CATALOG_END_MARKER, start)
        parsed = json.loads(raw[start:end].strip())
        if isinstance(parsed, dict):
            return parsed
        log_pricing_warning(f"定价目录顶层不是 JSON 对象: {path.name}")
    except FileNotFoundError:
        pass
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
        log_pricing_warning(f"解析定价目录失败，已回退内置默认规则 ({path.name}): {exc}")
    return {}


def _compile_single_rule(item: Any) -> CompiledRule | None:
    if not isinstance(item, dict):
        return None
    cands = item.get("candidates")
    if not isinstance(cands, list) or not cands:
        return None
    try:
        all_pats = tuple(re.compile(str(p), re.IGNORECASE) for p in (item.get("all") or []) if p)
        any_pats = tuple(re.compile(str(p), re.IGNORECASE) for p in (item.get("any") or []) if p)
    except re.error as exc:
        log_pricing_warning(f"忽略无效的 OpenRouter 匹配正则: {exc}")
        return None
    if not all_pats and not any_pats:
        return None
    clean_cands = tuple(str(c) for c in cands if isinstance(c, str) and c)
    return (all_pats, any_pats, clean_cands) if clean_cands else None


def _compile_openrouter_rules(raw_rules: Any) -> tuple[CompiledRule, ...]:
    if not isinstance(raw_rules, list):
        return ()
    compiled = [_compile_single_rule(item) for item in raw_rules]
    return tuple(rule for rule in compiled if rule is not None)


def _build_catalog_snapshot(path: Path, sig: tuple[int, int] | None) -> CatalogSnapshot:
    raw_cat = _parse_catalog_file(path) if sig is not None else {}
    or_url = str(raw_cat.get("openRouterModelsUrl") or FALLBACK_OPENROUTER_URL)
    raw_fx = raw_cat.get("fxSources")
    fx_sources = (
        tuple(
            (str(item["name"]), str(item["url"]))
            for item in raw_fx
            if isinstance(item, dict) and item.get("name") and item.get("url")
        )
        if isinstance(raw_fx, list) and raw_fx
        else FALLBACK_FX_SOURCES
    )
    raw_fams = raw_cat.get("defaultSyncFamilies")
    default_fams = (
        tuple(str(f) for f in raw_fams if isinstance(f, str) and f.strip())
        if isinstance(raw_fams, list) and raw_fams
        else FALLBACK_SYNC_FAMILIES
    )
    rules = _compile_openrouter_rules(raw_cat.get("openRouterRules"))
    return CatalogSnapshot(sig, raw_cat, or_url, fx_sources or FALLBACK_FX_SOURCES, default_fams, rules)


def get_catalog_snapshot(
    *,
    catalog_path: Path | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> CatalogSnapshot:
    """Return cached `CatalogSnapshot`, hot-reloading automatically when `pricing-catalog.js` changes."""
    global _CACHED_SNAPSHOT
    target = (catalog_path or CATALOG_PATH).resolve()
    sig = file_stat_sig(target, sleep_fn=sleep_fn)
    if catalog_path is not None and target != CATALOG_PATH.resolve():
        return _build_catalog_snapshot(target, sig)

    with _CATALOG_LOCK:
        if _CACHED_SNAPSHOT is not None and _CACHED_SNAPSHOT.sig == sig:
            return _CACHED_SNAPSHOT
    rebuilt = _build_catalog_snapshot(target, sig)
    with _CATALOG_LOCK:
        _CACHED_SNAPSHOT = rebuilt
    return rebuilt


def _match_claude_candidates(low_name: str) -> list[str]:
    if "claude" not in low_name:
        return []
    ver_match = _CLAUDE_VER_RE.search(low_name)
    for tier, default_ver in (("opus", "4.6"), ("sonnet", "4.6")):
        if tier not in low_name:
            continue
        if "5.5" in low_name:
            return [f"anthropic/claude-{tier}-5.5"]
        ver = ver_match.group(1) if ver_match else default_ver
        return [f"anthropic/claude-{tier}-{ver}"]
    return []


def _match_catalog_or_fallback(low_name: str, rules: tuple[CompiledRule, ...]) -> list[str]:
    if rules:
        for all_pats, any_pats, cands in rules:
            if all_pats and not all(p.search(low_name) for p in all_pats):
                continue
            if any_pats and not any(p.search(low_name) for p in any_pats):
                continue
            return list(cands)
        return []
    for pat, cands in _FALLBACK_KEYWORD_RULES:
        if pat.search(low_name):
            return list(cands)
    return []


def resolve_openrouter_candidates(family_name: str) -> list[str]:
    """Map a dashboard model family name to ordered candidate OpenRouter model IDs."""
    low_name = str(family_name or "").strip().lower()
    if not low_name or "context compaction" in low_name or "未记录模型" in low_name:
        return []

    claude_cands = _match_claude_candidates(low_name)
    if claude_cands:
        return claude_cands

    snap = get_catalog_snapshot()
    matched = _match_catalog_or_fallback(low_name, snap.rules)
    if matched:
        return matched

    gm = _GEMINI_VER_TIER_RE.search(low_name)
    if gm:
        ver, tier = gm.group(1), gm.group(2)
        return [f"google/gemini-{ver}-{tier}", f"google/gemini-{ver}-{tier}-preview"]
    return []
