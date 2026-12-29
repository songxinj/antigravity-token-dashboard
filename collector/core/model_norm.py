"""Canonical model name normalization and family context-window defaults."""

from __future__ import annotations

import re

from collector.core.constants import (
    CONTEXT_COMPACTION_MODEL,
    FAMILY_BASE_MAP,
    GEMINI_SUBFAMILIES,
    LEGACY_UNRECORDED_MODEL,
    MODEL_ENUM_MAP,
    MODEL_ID_MAP,
    PLACEHOLDER_MODEL_RE,
    TIER_PATTERNS,
    UNKNOWN_MODEL,
)
from collector.core.records import safe_nonneg_int

_PRO_TOKEN_RE = re.compile(r"(?:^|[^a-z0-9])pro(?:$|[^a-z0-9])")
_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9.]+")
_VERSION_TOKEN_RE = re.compile(r"^\d+(?:\.\d+)?$")

_GEMINI_GENERIC_TOKENS = frozenset((
    "gemini",
    "pro",
    "flash",
    "ultra",
    "nano",
    "thinking",
    "tiered",
    "preview",
    "latest",
    "default",
    "worker",
    "browser",
    "subagent",
    "compaction",
    "trial",
    "orchestrator",
    "agy",
    "high",
    "medium",
    "low",
    "xhigh",
    "extra",
    "minimal",
    "max",
    "none",
))

_SLUG_TIER_DISPLAY: dict[str, str] = {
    "xhigh": "XHigh",
    "extra": "Extra",
    "high": "High",
    "medium": "Medium",
    "low": "Low",
    "minimal": "Minimal",
    "none": "None",
    "max": "Max",
    "thinking": "Thinking",
    "tiered": "Tiered",
}

_TIER_ALT = "xhigh|extra|high|medium|low|minimal|none|max|thinking|tiered"
_ORCH_SLUG_RE = re.compile(r"^gemini-(?:pro-)?orchestrator-([a-z][a-z0-9]*)$")
_GEMINI_CODENAME_SLUG_RE = re.compile(
    rf"^gemini-(?:(\d+(?:\.\d+)?)-)?([a-z][a-z]+)(?:-(tiered))?(?:-({_TIER_ALT}))?$"
)
_GEMINI_TIERED_BASE_SLUG_RE = re.compile(
    rf"^gemini-(\d+(?:\.\d+)?)-(pro|flash)-({_TIER_ALT})$"
)
_CLAUDE_SLUG_RE = re.compile(
    rf"^claude-(opus|sonnet|haiku)-(\d+)(?:[.-](\d+))?(?:-({_TIER_ALT}))?$"
)


def _extract_gemini_codename(text: str) -> str | None:
    """Extract a dynamic Gemini/Orchestrator codename token, excluding generic qualifiers & versions."""
    if not text:
        return None
    tokens = [tok for tok in _TOKEN_SPLIT_RE.split(text.lower()) if tok]
    anchor_idx = -1
    for idx, tok in enumerate(tokens):
        if tok in ("gemini", "orchestrator"):
            anchor_idx = idx
            break
    if anchor_idx < 0:
        return None
    for tok in tokens[anchor_idx + 1 :]:
        if len(tok) < 2 or _VERSION_TOKEN_RE.match(tok) or tok in _GEMINI_GENERIC_TOKENS:
            continue
        if tok.isalpha():
            return tok
    return None


def _collect_gemini_subfamilies(text_l: str) -> set[str]:
    subs = {s for s in GEMINI_SUBFAMILIES if s in text_l}
    dyn = _extract_gemini_codename(text_l)
    if dyn:
        subs.add(dyn)
    return subs


def _extract_slug_tier(mid_l: str) -> str | None:
    if "-" not in mid_l:
        return None
    tail = mid_l.rsplit("-", 1)[-1]
    return _SLUG_TIER_DISPLAY.get(tail)


def _format_generic_model_slug(mid_l: str) -> str | None:
    """Humanize an unregistered canonical model slug into a readable display name preserving tier."""
    if not mid_l or mid_l.startswith("model_placeholder_"):
        return None

    m_orch = _ORCH_SLUG_RE.match(mid_l)
    if m_orch:
        code = m_orch.group(1)
        if code not in _GEMINI_GENERIC_TOKENS and code.isalpha():
            return f"Orchestrator ({code.capitalize()})"
        return None

    m_gem_base = _GEMINI_TIERED_BASE_SLUG_RE.match(mid_l)
    if m_gem_base:
        ver, kind, tier = m_gem_base.groups()
        return f"Gemini {ver} {kind.capitalize()} ({_SLUG_TIER_DISPLAY[tier]})"

    m_gem = _GEMINI_CODENAME_SLUG_RE.match(mid_l)
    if m_gem:
        ver, code, tiered, tier = m_gem.groups()
        if code in _GEMINI_GENERIC_TOKENS:
            return None
        parts = ["Gemini", *([ver] if ver else []), code.capitalize(), *(["Tiered"] if tiered else [])]
        base = " ".join(parts)
        return f"{base} ({_SLUG_TIER_DISPLAY[tier]})" if tier else base

    m_claude = _CLAUDE_SLUG_RE.match(mid_l)
    if m_claude:
        family, major, minor, tier = m_claude.groups()
        ver = f"{major}.{minor}" if minor is not None else major
        base = f"Claude {family.capitalize()} {ver}"
        return f"{base} ({_SLUG_TIER_DISPLAY[tier]})" if tier else base

    return None


def _has_cross_vendor_conflict(mid_l: str, lbl_l: str) -> bool:
    """Detect vendor conflict across Claude, Gemini, and GPT families."""
    mid_claude, mid_gemini, mid_gpt = "claude" in mid_l, "gemini" in mid_l, "gpt" in mid_l
    lbl_claude, lbl_gemini, lbl_gpt = "claude" in lbl_l, "gemini" in lbl_l, "gpt" in lbl_l
    if mid_claude and (lbl_gemini or lbl_gpt):
        return True
    if mid_gemini and (lbl_claude or lbl_gpt):
        return True
    return bool(mid_gpt and (lbl_claude or lbl_gemini))


def _is_label_obviously_mismatched(mid_l: str, lbl_l: str) -> bool:
    """Detect obvious UI parent-label mismatches against the executed model ID."""
    if not mid_l or not lbl_l:
        return False
    if mid_l.startswith("model_placeholder_") or _has_cross_vendor_conflict(mid_l, lbl_l):
        return True

    mid_sub = _collect_gemini_subfamilies(mid_l)
    lbl_sub = _collect_gemini_subfamilies(lbl_l)
    if mid_sub and lbl_sub and not (mid_sub & lbl_sub):
        return True
    if mid_sub and ("flash" in lbl_l or _PRO_TOKEN_RE.search(lbl_l)):
        return True
    if _PRO_TOKEN_RE.search(mid_l) and ("flash" in lbl_l or (lbl_sub and "orchestrator" not in mid_l)):
        return True
    if "flash" in mid_l and (lbl_sub or any(tok in lbl_l for tok in ("orchestrator", "pro"))):
        return True
    if ("orchestrator" in mid_l) != ("orchestrator" in lbl_l):
        return True
    if "tiered" in mid_l and "tiered" not in lbl_l:
        return True
    if ("opus" in mid_l and "sonnet" in lbl_l) or ("sonnet" in mid_l and "opus" in lbl_l):
        return True
    mid_tier = _extract_slug_tier(mid_l)
    lbl_tier = _extract_tier_from_label(lbl_l, ("XHigh", "High", "Medium", "Low")) if mid_tier else None
    return bool(mid_tier and lbl_tier and mid_tier != lbl_tier)


def _extract_tier_from_label(lbl_l: str, allowed_tiers: tuple[str, ...]) -> str | None:
    """Extract a reasoning tier token from a UI label using word boundaries (XHigh before High)."""
    if not lbl_l:
        return None
    for tier_name, pattern in TIER_PATTERNS:
        if tier_name in allowed_tiers and pattern.search(lbl_l):
            return tier_name
    return None


def _resolve_enum_id(mid_s: str, model_enum: int) -> int:
    if isinstance(model_enum, int) and not isinstance(model_enum, bool) and model_enum >= (1 << 63):
        enum_id = 0
    else:
        enum_id = safe_nonneg_int(model_enum)
    if enum_id == 0 and mid_s:
        ph_match = PLACEHOLDER_MODEL_RE.match(mid_s)
        if ph_match:
            return 1000 + int(ph_match.group(1))
    return enum_id


def normalize_model_name(
    mid: str,
    lbl: str,
    model_enum: int,
    *,
    default_unknown: str = UNKNOWN_MODEL,
) -> str:
    """Canonicalize model names: enum -> ID -> family -> validated UI label -> generic slug."""
    mid_s = mid.strip() if isinstance(mid, str) else ""
    lbl_s = lbl.strip() if isinstance(lbl, str) else ""
    mid_l = mid_s.lower()
    lbl_l = lbl_s.lower()
    enum_id = _resolve_enum_id(mid_s, model_enum)

    if enum_id in MODEL_ENUM_MAP:
        return MODEL_ENUM_MAP[enum_id]
    if mid_l in MODEL_ID_MAP:
        return MODEL_ID_MAP[mid_l]
    if mid_l in FAMILY_BASE_MAP:
        prefix, default_tier, allowed_tiers = FAMILY_BASE_MAP[mid_l]
        chosen = (
            _extract_tier_from_label(lbl_l, allowed_tiers)
            if lbl_l and not _is_label_obviously_mismatched(mid_l, lbl_l)
            else None
        )
        return f"{prefix} ({chosen or default_tier})"

    if lbl_s and "worker" not in mid_l and not _is_label_obviously_mismatched(mid_l, lbl_l):
        return lbl_s
    formatted_slug = _format_generic_model_slug(mid_l)
    if formatted_slug:
        return formatted_slug
    if mid_s:
        return mid_s
    if lbl_s:
        return lbl_s
    return default_unknown


def infer_model_ctx_limit(model_name: str) -> int:
    """Infer fallback context window limit for a canonical model when PB_CTX_INFO_LIMIT is absent."""
    if not model_name or model_name in (
        UNKNOWN_MODEL,
        LEGACY_UNRECORDED_MODEL,
        CONTEXT_COMPACTION_MODEL,
        "unknown",
    ):
        return 0
    low = model_name.lower()
    if "browser subagent" in low or "compaction" in low:
        return 0
    if "gemini" in low or "orchestrator" in low:
        return 1_000_000
    if "claude" in low:
        return 200_000
    if "gpt-oss" in low or "gpt" in low:
        return 128_000
    return 0
