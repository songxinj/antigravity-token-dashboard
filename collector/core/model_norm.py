"""Canonical model name normalization and family context-window defaults."""

from __future__ import annotations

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
    if mid_l.startswith("model_placeholder_"):
        return True
    if _has_cross_vendor_conflict(mid_l, lbl_l):
        return True

    mid_sub = {s for s in GEMINI_SUBFAMILIES if s in mid_l}
    lbl_sub = {s for s in GEMINI_SUBFAMILIES if s in lbl_l}
    if mid_sub and lbl_sub and not (mid_sub & lbl_sub):
        return True
    if mid_sub and "flash" in lbl_l:
        return True
    if "flash" in mid_l and any(
        token in lbl_l for token in ("orchestrator", "pro", *GEMINI_SUBFAMILIES)
    ):
        return True
    if ("orchestrator" in mid_l) != ("orchestrator" in lbl_l):
        return True
    if "tiered" in mid_l and "tiered" not in lbl_l:
        return True
    if ("opus" in mid_l and "sonnet" in lbl_l) or ("sonnet" in mid_l and "opus" in lbl_l):
        return True
    return False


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
    """Canonicalize model names with strict ground-truth priority: enum -> ID -> family -> UI label."""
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
