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

from server_core.cache import file_stat_sig, read_file_bytes_and_stat_with_retry

CATALOG_PATH = Path(__file__).resolve().parent.parent.parent / "assets" / "app" / "pricing-catalog.js"
_CATALOG_START_MARKER = "/*PRICING_CATALOG_JSON_START*/"
_CATALOG_END_MARKER = "/*PRICING_CATALOG_JSON_END*/"

FALLBACK_OPENROUTER_URL = "https://openrouter.ai/api/v1/models"
class FxSourceSpec(NamedTuple):
    name: str
    url: str
    fmt: str


FALLBACK_FX_SPECS: tuple[FxSourceSpec, ...] = (
    FxSourceSpec("ExchangeRate-API", "https://open.er-api.com/v6/latest/USD", "er_api"),
    FxSourceSpec(
        "Fawaz Currency API",
        "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json",
        "fawaz",
    ),
    FxSourceSpec("Frankfurter (ECB)", "https://api.frankfurter.dev/v1/latest?base=USD&symbols=CNY", "frankfurter"),
)
FALLBACK_FX_SOURCES: tuple[tuple[str, str], ...] = tuple((s.name, s.url) for s in FALLBACK_FX_SPECS)
FALLBACK_SYNC_FAMILIES: tuple[str, ...] = (
    "Gemini 4 Neon",
    "Gemini 4 Hydrogen",
    "Gemini 4 Argon",
    "Gemini 4 Carbon",
    "Gemini Helium",
    "Gemini 3.8 Flash",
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

_TIER_WORDS = r"(?:xhigh|extra|high|medium|low|minimal|none|max|thinking|tiered)"
_PAREN_TIER_SUFFIX_RE = re.compile(rf"\s*\(\s*{_TIER_WORDS}\s*\)\s*$", re.IGNORECASE)
_BARE_TIERED_SUFFIX_RE = re.compile(r"\s+tiered\s*$", re.IGNORECASE)
_HYPHEN_TIER_SUFFIX_RE = re.compile(rf"-{_TIER_WORDS}\s*$", re.IGNORECASE)

_CLAUDE_TIER_VER_RE = re.compile(r"\b(opus|sonnet|haiku)\b(?:\s*(\d+(?:[.-]\d+)?))?")
_GEMINI_VER_TIER_RE = re.compile(r"gemini[^0-9]*(\d+(?:\.\d+)?)\s*(pro|flash)\b")
_GEMINI_CODENAME_RE = re.compile(r"\bgemini(?:\s+(\d+(?:\.\d+)?))?\s+([a-z][a-z0-9-]{2,})\b")
_ORCHESTRATOR_CODENAME_RE = re.compile(r"\borchestrator\s*\(\s*([a-z][a-z0-9-]{2,})\s*\)")
_GPT_FAMILY_RE = re.compile(r"\bgpt[-\s]+([a-z0-9][a-z0-9.\s-]*)$")
_NON_CODENAME_WORDS = frozenset(
    ("pro", "flash", "ultra", "nano", "browser", "worker", "context", "compaction", "tiered")
)
_GPT_OSS_120B_RE = re.compile(r"gpt-?oss.*120b")

_FALLBACK_KEYWORD_RULES: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (re.compile(r"\bneon\b"), ("google/gemini-4-neon", "~google/gemini-neon-latest")),
    (re.compile(r"hydrogen"), ("google/gemini-4-hydrogen",)),
    (re.compile(r"\bargon\b"), ("google/gemini-4-argon",)),
    (re.compile(r"\bcarbon\b"), ("google/gemini-4-carbon", "~google/gemini-carbon-latest")),
    (re.compile(r"\bhelium\b"), ("google/gemini-helium", "google/gemini-4-helium", "~google/gemini-helium-latest")),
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
    fx_source_specs: tuple[FxSourceSpec, ...] = FALLBACK_FX_SPECS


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


def _infer_fx_format(name: str, explicit_fmt: Any) -> str:
    fmt = str(explicit_fmt or "").strip().lower()
    if fmt:
        return fmt
    low = name.strip().lower()
    if "fawaz" in low:
        return "fawaz"
    if "exchangerate" in low or "er-api" in low:
        return "er_api"
    return "frankfurter"


def _parse_catalog_file(
    path: Path,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[dict[str, Any], tuple[int, int] | None, bool]:
    """Atomically read and parse `pricing-catalog.js`; return `(catalog_dict, fd_sig, cacheable)`."""
    try:
        raw_bytes, mtime_ns, size = read_file_bytes_and_stat_with_retry(path, sleep_fn=sleep_fn)
        raw = raw_bytes.decode("utf-8")
        start = raw.index(_CATALOG_START_MARKER) + len(_CATALOG_START_MARKER)
        end = raw.index(_CATALOG_END_MARKER, start)
        parsed = json.loads(raw[start:end].strip())
        if isinstance(parsed, dict):
            return parsed, (mtime_ns, size), True
        log_pricing_warning(f"定价目录顶层不是 JSON 对象: {path.name}")
        return {}, None, False
    except FileNotFoundError:
        return {}, None, True
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
        log_pricing_warning(f"解析定价目录失败，已回退内置默认规则 ({path.name}): {exc}")
        return {}, None, False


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


def _parse_fx_specs(raw_fx: Any) -> tuple[FxSourceSpec, ...]:
    if not isinstance(raw_fx, list) or not raw_fx:
        return FALLBACK_FX_SPECS
    specs = tuple(
        FxSourceSpec(str(item["name"]), str(item["url"]), _infer_fx_format(str(item["name"]), item.get("format")))
        for item in raw_fx
        if isinstance(item, dict) and item.get("name") and item.get("url")
    )
    return specs or FALLBACK_FX_SPECS


def _build_catalog_snapshot(
    path: Path,
    sig: tuple[int, int] | None,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[CatalogSnapshot, bool]:
    if sig is None:
        raw_cat, eff_sig, cacheable = {}, None, True
    else:
        raw_cat, eff_sig, cacheable = _parse_catalog_file(path, sleep_fn=sleep_fn)
    or_url = str(raw_cat.get("openRouterModelsUrl") or FALLBACK_OPENROUTER_URL)
    fx_specs = _parse_fx_specs(raw_cat.get("fxSources"))
    fx_sources = tuple((s.name, s.url) for s in fx_specs)
    raw_fams = raw_cat.get("defaultSyncFamilies")
    default_fams = (
        tuple(str(f) for f in raw_fams if isinstance(f, str) and f.strip())
        if isinstance(raw_fams, list) and raw_fams
        else FALLBACK_SYNC_FAMILIES
    )
    rules = _compile_openrouter_rules(raw_cat.get("openRouterRules"))
    snap = CatalogSnapshot(eff_sig, raw_cat, or_url, fx_sources, default_fams, rules, fx_specs)
    return snap, cacheable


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
        rebuilt, _ = _build_catalog_snapshot(target, sig, sleep_fn=sleep_fn)
        return rebuilt

    with _CATALOG_LOCK:
        if _CACHED_SNAPSHOT is not None and _CACHED_SNAPSHOT.sig == sig:
            return _CACHED_SNAPSHOT
    rebuilt, cacheable = _build_catalog_snapshot(target, sig, sleep_fn=sleep_fn)
    if cacheable:
        with _CATALOG_LOCK:
            _CACHED_SNAPSHOT = rebuilt
    return rebuilt


def _strip_pricing_tier_suffixes(family_name: str) -> str:
    """Iteratively strip trailing tier/mode suffixes so all tiers share one canonical model price."""
    cur = " ".join(str(family_name or "").strip().split())
    while cur:
        nxt = _PAREN_TIER_SUFFIX_RE.sub("", cur).strip()
        nxt = _BARE_TIERED_SUFFIX_RE.sub("", nxt).strip()
        nxt = _HYPHEN_TIER_SUFFIX_RE.sub("", nxt).strip()
        if nxt == cur:
            break
        cur = nxt
    return " ".join(cur.split())


def _dedupe_strs(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _match_claude_candidates(low_name: str) -> list[str]:
    if "claude" not in low_name:
        return []
    match = _CLAUDE_TIER_VER_RE.search(low_name)
    if not match:
        return []
    tier = match.group(1)
    ver_raw = "5.5" if "5.5" in low_name else (match.group(2) or "4.6")
    ver_dot = ver_raw.replace("-", ".")
    ver_dash = ver_dot.replace(".", "-")
    return _dedupe_strs([
        f"anthropic/claude-{tier}-{ver_dot}",
        f"anthropic/claude-{tier}-{ver_dash}",
        f"anthropic/claude-{ver_dot}-{tier}",
        f"anthropic/claude-{ver_dash}-{tier}",
    ])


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


def _match_codename_candidates(low_name: str) -> list[str]:
    """L2 heuristic: derive OpenRouter IDs for `Gemini [ver] <Codename>` or `Orchestrator (<Codename>)`."""
    orch = _ORCHESTRATOR_CODENAME_RE.search(low_name)
    if orch:
        codename = orch.group(1).strip("-")
        if codename and codename not in _NON_CODENAME_WORDS:
            return [f"google/gemini-{codename}", f"google/gemini-4-{codename}", f"~google/gemini-{codename}-latest"]
        return []
    gem = _GEMINI_CODENAME_RE.search(low_name)
    if not gem:
        return []
    ver, codename = gem.group(1), gem.group(2).strip("-")
    if not codename or codename in _NON_CODENAME_WORDS:
        return []
    cands = [f"google/gemini-{codename}"]
    if ver:
        cands.append(f"google/gemini-{ver}-{codename}")
    cands.extend([f"google/gemini-4-{codename}", f"~google/gemini-{codename}-latest"])
    return _dedupe_strs(cands)


def _match_gpt_candidates(low_name: str) -> list[str]:
    match = _GPT_FAMILY_RE.search(low_name)
    if not match:
        return []
    rest = re.sub(r"[\s-]+", "-", match.group(1).strip()).strip("-")
    if not rest:
        return []
    slug = f"gpt-{rest}"
    return _dedupe_strs([f"openai/{slug}", f"openai/{slug.replace('.', '-')}"])


def resolve_openrouter_candidates(family_name: str) -> list[str]:
    """Map a dashboard model family name to ordered OpenRouter IDs (strip tiers -> L1 -> L2)."""
    low_name = _strip_pricing_tier_suffixes(family_name).lower()
    if not low_name or "context compaction" in low_name or "未记录模型" in low_name:
        return []

    snap = get_catalog_snapshot()
    matched = _match_catalog_or_fallback(low_name, snap.rules)
    if matched:
        return matched

    claude_cands = _match_claude_candidates(low_name)
    if claude_cands:
        return claude_cands

    gm = _GEMINI_VER_TIER_RE.search(low_name)
    if gm:
        ver, tier = gm.group(1), gm.group(2)
        return [f"google/gemini-{ver}-{tier}", f"google/gemini-{ver}-{tier}-preview"]

    codename_cands = _match_codename_candidates(low_name)
    if codename_cands:
        return codename_cands

    return _match_gpt_candidates(low_name)
