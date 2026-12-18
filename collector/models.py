"""Core constants, record schemas, shared timestamp validation, and canonical model normalization."""

from __future__ import annotations

import math
import re
import sys
import time
from typing import Any, NamedTuple

# ---------------------------------------------------------------------------
# Constants & Schema Definitions
# ---------------------------------------------------------------------------

TOKEN_FIELDS = ("input_tokens", "cache_read_tokens", "output_tokens")
SIBLING_DIR_NAMES = ("antigravity-ide", "antigravity-cli")

USER_REQUEST_RE = re.compile(
    r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL | re.IGNORECASE
)
OPEN_USER_REQUEST_RE = re.compile(r"^\s*<USER_REQUEST>\s*", re.IGNORECASE)
CLOSE_USER_REQUEST_RE = re.compile(r"\s*</USER_REQUEST>\s*$", re.IGNORECASE)
WIN_DRIVE_URI_RE = re.compile(r"^[A-Za-z](?:%3A|:)")
PLACEHOLDER_MODEL_RE = re.compile(r"^MODEL_PLACEHOLDER_M(\d+)$", re.IGNORECASE)

TIER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("XHigh", re.compile(r"\bxhigh\b", re.IGNORECASE)),
    ("High", re.compile(r"\bhigh\b", re.IGNORECASE)),
    ("Medium", re.compile(r"\bmedium\b", re.IGNORECASE)),
    ("Low", re.compile(r"\blow\b", re.IGNORECASE)),
)

GEMINI_SUBFAMILIES = ("hydrogen", "neon", "argon", "carbon")

NO_WORKSPACE_LABEL = "(无工作区)"
CONTEXT_COMPACTION_MODEL = "Context Compaction"
LEGACY_UNRECORDED_MODEL = "未记录模型 (旧日志)"
UNKNOWN_MODEL = "未知模型"

LOW_QUALITY_TITLE_PREFIXES = ("/", "已启动", "正在", "已完成")
MAX_PREVIEW_TITLE_LEN = 80
MAX_FALLBACK_TITLE_LEN = 60
MAX_CACHED_FIRST_USER_LEN = 512

MIN_DUR_SEC = 1
MAX_DUR_SEC = 600
NATIVE_MIN_DUR_SEC = 0.1
NATIVE_MAX_DUR_SEC = 600.0
MAX_PROTO_BLOB_BYTES = 64 * 1024 * 1024
MAX_STEP_META_BYTES = 64 * 1024
MAX_TOOL_META_BYTES = 4 * 1024 * 1024
TOOL_MAX_DUR_SEC = 3600.0
MAX_TRANSCRIPT_STEP_GAP = 2
MIN_VALID_EPOCH_SEC = 946_684_800  # 2000-01-01T00:00:00Z (matches assets/app/state.js)
MAX_VALID_EPOCH_SEC = 4_102_444_800  # 2100-01-01T00:00:00Z
MAX_FUTURE_TS_SKEW_SEC = 366 * 86400
MIN_CTX_LIMIT_TOKENS = 1_000
MAX_CTX_LIMIT_TOKENS = 100_000_000
MIN_COMPACTION_TOKENS = 1_000
COMPACTION_PAYLOAD_SCAN_BYTES = 8192
COMPACTION_CONTENT_MARKERS = ("<summary>", "resuming from a compaction")
COMPACTION_BYTES_MARKERS = (b"<summary>", b"resuming from a compaction")

SQLITE_RETRY_ATTEMPTS = 3
SQLITE_RETRY_DELAY_SEC = 0.15
TRANSCRIPT_READ_CHUNK_BYTES = 512 * 1024
TRANSCRIPT_WHOLE_READ_LIMIT = 16 * 1024 * 1024

CACHE_SCHEMA_VERSION = 11
CACHE_FILENAME = ".collect_cache.json"

# Payload 8-tuple record indices: [ts, convIdx, modelIdx, inp, cache_read, out, dur_s, kind]
REC_TS = 0
REC_CONV = 1
REC_MODEL = 2
REC_INP = 3
REC_CACHE = 4
REC_OUT = 5
REC_DUR = 6
REC_KIND = 7

# Payload 9-tuple tool_call indices: [ts, convIdx, modelIdx, toolIdx, dur_s, status, inp, cache_read, out]
TC_TS = 0
TC_CONV = 1
TC_MODEL = 2
TC_TOOL = 3
TC_DUR = 4
TC_STATUS = 5
TC_INP = 6
TC_CACHE = 7
TC_OUT = 8

# Tool call status values (tc[5])
TOOL_STATUS_OK = 0
TOOL_STATUS_ERROR = 1
TOOL_STATUS_CANCELLED = 2
TOOL_STATUS_OTHER = 3

# Record kind values (rec[7])
KIND_REGULAR = 0
KIND_COMPACTION = 1
KIND_BROWSER_SUBAGENT = 2

# Native DB `steps.step_type` values
STEP_TYPE_USER_INPUT = 14
STEP_TYPE_PLANNER_RESPONSE = 15
STEP_TYPE_CHECKPOINT = 23
STEP_TYPE_BROWSER_SUBAGENT = 85

# Native DB `steps.status` values
STEP_STATUS_RUNNING = 2
STEP_STATUS_DONE = 3
STEP_STATUS_SUPERSEDED = 5
STEP_STATUS_CANCELLED = 6
STEP_STATUS_ERROR = 7

# Protobuf field numbers: top-level `gen_metadata.data`
PB_GEN_WRAPPED = 1
PB_GEN_STEP_INDICES = 2
PB_GEN_STREAM_ERROR = 5

# Protobuf field numbers: `wrapped` submessage inside `gen_metadata.data`
PB_WRAPPED_MODEL_ENUM = 3
PB_WRAPPED_USAGE = 4
PB_WRAPPED_TIMING_CTX = 9
PB_WRAPPED_TTFT = 11
PB_WRAPPED_STREAM_DUR = 12
PB_WRAPPED_ERROR_INFO = 17
PB_WRAPPED_MODEL_ID = 19
PB_WRAPPED_MODEL_LABEL = 21

# Protobuf field numbers: `usage` submessage (shared by gen_metadata & step metadata)
PB_USAGE_MODEL_ENUM = 1
PB_USAGE_INPUT_TOKENS = 2
PB_USAGE_OUTPUT_TOKENS = 3
PB_USAGE_CACHE_READ_TOKENS = 5

# Protobuf field numbers: `wrapped[9]` (timing/context) & nested submessages
PB_W9_TIMESTAMP = 4
PB_W9_CONTEXT_INFO = 10
PB_CTX_INFO_LIMIT = 4
PB_ERR_INFO_FLAG = 3

# Protobuf field numbers: `steps.metadata`
PB_STEP_CREATED_TS = 1
PB_STEP_TOOL_CALL = 4
PB_STEP_STARTED_TS = 6
PB_STEP_ALT_STARTED_TS = 7
PB_STEP_ALT_TS_8 = 8
PB_STEP_USAGE = 9
PB_STEP_MODEL_ENUM = 11
PB_STEP_ALT_TS_32 = 32
PB_TOOL_CALL_NAME = 2

# Protobuf field numbers: google.protobuf.Timestamp / Duration
PB_TS_SECONDS = 1
PB_TS_NANOS = 2
PB_DUR_SECONDS = 1
PB_DUR_NANOS = 2

# Authoritative ModelOrAlias enum -> canonical display name (never overridden by parent UI label).
MODEL_ENUM_MAP: dict[int, str] = {
    342: "GPT-OSS 120B (Medium)",
    1016: "Gemini 3.1 Pro (High)",
    1018: "Gemini Browser Subagent",
    1026: "Claude Opus 4.6 (Thinking)",
    1035: "Claude Sonnet 4.6 (Thinking)",
    1050: "Gemini Flash (Compaction)",
    1298: "Gemini 3.7 Flash (High)",
    1318: "Gemini 3.8 Flash (High)",
    1319: "Gemini 3.8 Flash (Medium)",
    1320: "Gemini 3.8 Flash (Low)",
    1322: "Gemini 3.8 Flash (Tiered)",
    1400: "Claude Opus 5.5 (Low)",
    1401: "Claude Opus 5.5 (Medium)",
    1402: "Claude Opus 5.5 (High)",
    1403: "Claude Sonnet 5.5 (Low)",
    1404: "Claude Sonnet 5.5 (Medium)",
    1405: "Claude Sonnet 5.5 (High)",
    1417: "Gemini 4 Argon (High)",
    1418: "Gemini 4 Argon (Medium)",
    1419: "Gemini 4 Argon (Low)",
    1427: "Gemini 4 Carbon (High)",
    1438: "Gemini 4 Carbon (Low)",
    1525: "Gemini 4 Hydrogen (High)",
    1526: "Gemini 4 Hydrogen (Medium)",
    1527: "Gemini 4 Hydrogen (Low)",
    1528: "Gemini 4 Hydrogen (XHigh)",
    1530: "Gemini 4 Hydrogen Tiered (High)",
    1532: "Gemini 4 Neon (High)",
    1533: "Gemini 4 Neon (Medium)",
    1534: "Gemini 4 Neon (Low)",
    1535: "Gemini 4 Neon (XHigh)",
    1537: "Orchestrator (Neon)",
    1668: "Orchestrator (Argon)",
    1669: "Gemini Flash Worker",
}

# Exact execution / transcript model IDs (lowercase) -> canonical display name.
MODEL_ID_MAP: dict[str, str] = {
    "gemini-flash-worker-agy": "Gemini Flash Worker",
    "gemini-3.8-flash-tiered": "Gemini 3.8 Flash (Tiered)",
    "gemini-3.8-flash-n": "Gemini 3.8 Flash (High)",
    "gemini-3.8-flash-high": "Gemini 3.8 Flash (High)",
    "gemini-3.8-flash-medium": "Gemini 3.8 Flash (Medium)",
    "gemini-3.8-flash-low": "Gemini 3.8 Flash (Low)",
    "gemini-3.7-flash-high": "Gemini 3.7 Flash (High)",
    "gemini-3.7-flash-medium": "Gemini 3.7 Flash (Medium)",
    "gemini-3.7-flash-low": "Gemini 3.7 Flash (Low)",
    "gemini-4-hydrogen-tiered-high": "Gemini 4 Hydrogen Tiered (High)",
    "gemini-4-hydrogen-xhigh": "Gemini 4 Hydrogen (XHigh)",
    "gemini-4-hydrogen-high": "Gemini 4 Hydrogen (High)",
    "gemini-4-hydrogen-medium": "Gemini 4 Hydrogen (Medium)",
    "gemini-4-hydrogen-low": "Gemini 4 Hydrogen (Low)",
    "gemini-4-neon-xhigh": "Gemini 4 Neon (XHigh)",
    "gemini-4-neon-high": "Gemini 4 Neon (High)",
    "gemini-4-neon-medium": "Gemini 4 Neon (Medium)",
    "gemini-4-neon-low": "Gemini 4 Neon (Low)",
    "gemini-4-carbon-high": "Gemini 4 Carbon (High)",
    "gemini-4-carbon-medium": "Gemini 4 Carbon (Medium)",
    "gemini-4-carbon-low": "Gemini 4 Carbon (Low)",
    "gemini-4-argon-high": "Gemini 4 Argon (High)",
    "gemini-4-argon-medium": "Gemini 4 Argon (Medium)",
    "gemini-4-argon-low": "Gemini 4 Argon (Low)",
    "gemini-4-argon-trial-high": "Gemini 4 Argon (High)",
    "gemini-4-argon-trial-medium": "Gemini 4 Argon (Medium)",
    "gemini-4-argon-trial-low": "Gemini 4 Argon (Low)",
    "gemini-pro-orchestrator-g1-pro": "Orchestrator (Argon)",
    "gemini-pro-orchestrator-neon": "Orchestrator (Neon)",
    "gemini-pro-default": "Gemini 3.1 Pro (High)",
    "claude-sonnet-4-6": "Claude Sonnet 4.6 (Thinking)",
    "claude-opus-4-6-thinking": "Claude Opus 4.6 (Thinking)",
    "claude-opus-5-5-high": "Claude Opus 5.5 (High)",
    "claude-opus-5-5-medium": "Claude Opus 5.5 (Medium)",
    "claude-opus-5-5-low": "Claude Opus 5.5 (Low)",
    "claude-sonnet-5-5-high": "Claude Sonnet 5.5 (High)",
    "claude-sonnet-5-5-medium": "Claude Sonnet 5.5 (Medium)",
    "claude-sonnet-5-5-low": "Claude Sonnet 5.5 (Low)",
    "gpt-oss-120b-medium": "GPT-OSS 120B (Medium)",
}

# Tier-less family IDs (when enum_id == 0): (display_prefix, default_tier, allowed_tiers)
FAMILY_BASE_MAP: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "gemini-3.8-flash": ("Gemini 3.8 Flash", "High", ("High", "Medium", "Low")),
    "gemini-3.7-flash": ("Gemini 3.7 Flash", "High", ("High", "Medium", "Low")),
    "gemini-4-hydrogen": ("Gemini 4 Hydrogen", "High", ("XHigh", "High", "Medium", "Low")),
    "gemini-4-neon": ("Gemini 4 Neon", "High", ("XHigh", "High", "Medium", "Low")),
    "gemini-4-carbon": ("Gemini 4 Carbon", "High", ("High", "Medium", "Low")),
    "gemini-4-argon": ("Gemini 4 Argon", "Medium", ("High", "Medium", "Low")),
    "gemini-4-argon-trial": ("Gemini 4 Argon", "Medium", ("High", "Medium", "Low")),
}

WANTED_GEN_TOP_FIELDS = frozenset((PB_GEN_WRAPPED, PB_GEN_STREAM_ERROR))
MERGE_GEN_TOP_FIELDS = frozenset((PB_GEN_WRAPPED,))

WANTED_GEN_WRAPPED_FIELDS = frozenset((
    PB_WRAPPED_MODEL_ENUM, PB_WRAPPED_USAGE, PB_WRAPPED_TIMING_CTX, PB_WRAPPED_TTFT,
    PB_WRAPPED_STREAM_DUR, PB_WRAPPED_ERROR_INFO, PB_WRAPPED_MODEL_ID, PB_WRAPPED_MODEL_LABEL,
))
# Exclude scalar string fields PB_WRAPPED_MODEL_ID (19) & PB_WRAPPED_MODEL_LABEL (21) from merging.
MERGE_GEN_WRAPPED_FIELDS = frozenset((
    PB_WRAPPED_USAGE, PB_WRAPPED_TIMING_CTX, PB_WRAPPED_TTFT, PB_WRAPPED_STREAM_DUR, PB_WRAPPED_ERROR_INFO,
))

WANTED_GEN_USAGE_FIELDS = frozenset((
    PB_USAGE_MODEL_ENUM, PB_USAGE_INPUT_TOKENS, PB_USAGE_OUTPUT_TOKENS, PB_USAGE_CACHE_READ_TOKENS,
))
WANTED_GEN_W9_FIELDS = frozenset((PB_W9_TIMESTAMP, PB_W9_CONTEXT_INFO))
MERGE_GEN_W9_FIELDS = frozenset((PB_W9_TIMESTAMP, PB_W9_CONTEXT_INFO))

WANTED_STEP_META_FIELDS = frozenset((PB_STEP_CREATED_TS, PB_STEP_MODEL_ENUM))
MERGE_STEP_META_FIELDS = frozenset((PB_STEP_CREATED_TS,))

WANTED_STEP_CHECKPOINT_META_FIELDS = frozenset((PB_STEP_USAGE,))
MERGE_STEP_CHECKPOINT_META_FIELDS = frozenset((PB_STEP_USAGE,))

WANTED_STEP_SPECIAL_META_FIELDS = frozenset((
    PB_STEP_CREATED_TS, PB_STEP_ALT_TS_8, PB_STEP_USAGE, PB_STEP_MODEL_ENUM, PB_STEP_ALT_TS_32,
))
MERGE_STEP_SPECIAL_META_FIELDS = frozenset((
    PB_STEP_CREATED_TS, PB_STEP_ALT_TS_8, PB_STEP_USAGE, PB_STEP_ALT_TS_32,
))

WANTED_STEP_TOOL_META_FIELDS = frozenset((
    PB_STEP_CREATED_TS, PB_STEP_TOOL_CALL, PB_STEP_STARTED_TS, PB_STEP_ALT_STARTED_TS,
    PB_STEP_ALT_TS_8, PB_STEP_MODEL_ENUM, PB_STEP_ALT_TS_32,
))
MERGE_STEP_TOOL_META_FIELDS = frozenset((
    PB_STEP_CREATED_TS, PB_STEP_TOOL_CALL, PB_STEP_STARTED_TS, PB_STEP_ALT_STARTED_TS,
    PB_STEP_ALT_TS_8, PB_STEP_ALT_TS_32,
))
WANTED_TOOL_CALL_FIELDS = frozenset((PB_TOOL_CALL_NAME,))

WANTED_SINGLE_FIELD_1 = frozenset((PB_TS_SECONDS,))
WANTED_SINGLE_FIELD_3 = frozenset((PB_ERR_INFO_FLAG,))
WANTED_SINGLE_FIELD_4 = frozenset((PB_CTX_INFO_LIMIT,))
WANTED_DURATION_FIELDS = frozenset((PB_DUR_SECONDS, PB_DUR_NANOS))


class RawRecord(NamedTuple):
    ts: int
    model: str
    inp: int
    cache_read: int
    out: int
    dur_s: int | float
    kind: int = KIND_REGULAR


class RawToolCall(NamedTuple):
    ts: int
    model: str
    tool: str
    dur_s: float
    status: int
    inp: int = 0
    cache_read: int = 0
    out: int = 0


class ModelTotals(NamedTuple):
    inp: int
    cache_read: int
    out: int
    total: int
    requests: int


class _NativeDbExtractionBase(NamedTuple):
    db_ok: bool
    raw_records: list[RawRecord]
    user_msgs: int
    first_user_content: str | None
    step_models: dict[int, int]
    default_enum: int
    used_meta_ts: bool
    ctx_limit: int = 0
    compactions: int = 0


class NativeDbExtraction(_NativeDbExtractionBase):
    """Structured 9-tuple-unpacking compatible result of `collect_native_db_raw` with `.raw_tools`."""

    raw_tools: tuple[RawToolCall, ...] | list[RawToolCall]
    transcript_ok: bool

    def __new__(
        cls,
        db_ok: bool,
        raw_records: list[RawRecord],
        user_msgs: int,
        first_user_content: str | None,
        step_models: dict[int, int],
        default_enum: int,
        used_meta_ts: bool,
        ctx_limit: int = 0,
        compactions: int = 0,
        raw_tools: tuple[RawToolCall, ...] | list[RawToolCall] = (),
        transcript_ok: bool = True,
    ) -> NativeDbExtraction:
        obj = super().__new__(
            cls,
            db_ok,
            raw_records,
            user_msgs,
            first_user_content,
            step_models,
            default_enum,
            used_meta_ts,
            ctx_limit,
            compactions,
        )
        obj.raw_tools = raw_tools
        obj.transcript_ok = bool(transcript_ok)
        return obj


class ExtractedConversation(NamedTuple):
    conv_id: str
    source_kind: str  # "native_db" | "transcript" | "empty"
    raw_records: list[RawRecord]
    user_msgs: int
    first_user_content: str | None
    step_models: dict[int, int]
    default_enum: int
    first_user_checked: bool
    cacheable: bool
    used_meta_ts: bool
    ctx_limit: int = 0
    compactions: int = 0
    raw_tools: tuple[RawToolCall, ...] | list[RawToolCall] = ()


# ---------------------------------------------------------------------------
# Stdio, Timestamp Bounds & Numeric / Token Helpers
# ---------------------------------------------------------------------------


def configure_stdio() -> None:
    """Safely configure UTF-8 stdout/stderr when streams exist (pythonw-safe)."""
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def log_stderr(message: str) -> None:
    """Write a diagnostic message to stderr if stderr is available."""
    if sys.stderr is None:
        return
    try:
        print(message, file=sys.stderr)
    except Exception:
        pass


def max_valid_epoch_sec(now_ts: int | float | None = None) -> int:
    """Return shared upper bound for valid record timestamps (now + 366d, capped at 2100-01-01)."""
    now_val = int(time.time()) if now_ts is None else int(now_ts)
    return min(MAX_VALID_EPOCH_SEC, now_val + MAX_FUTURE_TS_SKEW_SEC)


def is_valid_record_ts(ts: Any, *, max_ts: int | None = None) -> bool:
    """Single shared timestamp validator across proto, sources, transcript, pipeline, and db."""
    if isinstance(ts, bool) or not isinstance(ts, (int, float)):
        return False
    if not math.isfinite(ts):
        return False
    upper = max_valid_epoch_sec() if max_ts is None else max_ts
    return MIN_VALID_EPOCH_SEC <= ts <= upper


def safe_nonneg_int(value: Any) -> int:
    """Convert numeric token counts safely to a non-negative integer."""
    if value is None or isinstance(value, bool):
        return 0
    try:
        return max(0, int(value))
    except Exception:
        return 0


def has_valid_tokens(entry: dict[str, Any]) -> bool:
    """Return True if a PLANNER_RESPONSE or CHECKPOINT entry carries non-zero token counts."""
    if entry.get("type") not in ("PLANNER_RESPONSE", "CHECKPOINT"):
        return False
    if not any(entry.get(k) is not None for k in TOKEN_FIELDS):
        return False
    inp = safe_nonneg_int(entry.get("input_tokens"))
    cch = safe_nonneg_int(entry.get("cache_read_tokens"))
    out = safe_nonneg_int(entry.get("output_tokens"))
    return (inp + cch + out) > 0


# ---------------------------------------------------------------------------
# Model Normalization Helpers
# ---------------------------------------------------------------------------


def _is_label_obviously_mismatched(mid_l: str, lbl_l: str) -> bool:
    """Detect obvious UI parent-label mismatches against the executed model ID."""
    if not mid_l or not lbl_l:
        return False

    # Never let an unrelated parent UI label overwrite an unmapped placeholder model ID.
    if mid_l.startswith("model_placeholder_"):
        return True

    # Cross-vendor guards (Claude vs Gemini vs GPT).
    mid_is_claude = "claude" in mid_l
    mid_is_gemini = "gemini" in mid_l
    mid_is_gpt = "gpt" in mid_l
    lbl_is_claude = "claude" in lbl_l
    lbl_is_gemini = "gemini" in lbl_l
    lbl_is_gpt = "gpt" in lbl_l
    if mid_is_claude and (lbl_is_gemini or lbl_is_gpt):
        return True
    if mid_is_gemini and (lbl_is_claude or lbl_is_gpt):
        return True
    if mid_is_gpt and (lbl_is_claude or lbl_is_gemini):
        return True

    # Gemini subfamily mutual exclusion (hydrogen vs neon vs argon vs carbon vs flash).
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

    if "tiered" in mid_l and "tiered" not in lbl_l:
        return True
    if "opus" in mid_l and "sonnet" in lbl_l:
        return True
    if "sonnet" in mid_l and "opus" in lbl_l:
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


def normalize_model_name(
    mid: str,
    lbl: str,
    model_enum: int,
    *,
    default_unknown: str = UNKNOWN_MODEL,
) -> str:
    """Canonicalize model names with strict ground-truth priority.

    Priority order:
      1. Authoritative `MODEL_ENUM_MAP[enum_id]` (never overridden by parent UI label).
      2. Exact execution/transcript ID `MODEL_ID_MAP[mid_l]`.
      3. Tier-less family ID `FAMILY_BASE_MAP[mid_l]` + word-boundary label tier fallback.
      4. Future/unlisted models: non-mismatched UI label -> raw mid -> raw lbl -> default_unknown.
    """
    mid_s = mid.strip() if isinstance(mid, str) else ""
    lbl_s = lbl.strip() if isinstance(lbl, str) else ""
    mid_l = mid_s.lower()
    lbl_l = lbl_s.lower()
    if isinstance(model_enum, int) and not isinstance(model_enum, bool) and model_enum >= (1 << 63):
        enum_id = 0
    else:
        enum_id = safe_nonneg_int(model_enum)

    if enum_id == 0 and mid_s:
        ph_match = PLACEHOLDER_MODEL_RE.match(mid_s)
        if ph_match:
            enum_id = 1000 + int(ph_match.group(1))

    # 1. Authoritative enum map (immune to parent UI label drift).
    if enum_id in MODEL_ENUM_MAP:
        return MODEL_ENUM_MAP[enum_id]

    # 2. Exact model ID map (covers transcript fallback and tier-suffixed IDs).
    if mid_l in MODEL_ID_MAP:
        return MODEL_ID_MAP[mid_l]

    # 3. Tier-less family IDs (enum absent): check word-boundary tier in non-mismatched label.
    if mid_l in FAMILY_BASE_MAP:
        prefix, default_tier, allowed_tiers = FAMILY_BASE_MAP[mid_l]
        chosen_tier: str | None = None
        if lbl_l and not _is_label_obviously_mismatched(mid_l, lbl_l):
            chosen_tier = _extract_tier_from_label(lbl_l, allowed_tiers)
        return f"{prefix} ({chosen_tier or default_tier})"

    # 4. Unlisted future models: prefer UI label unless worker or obviously mismatched.
    if lbl_s and "worker" not in mid_l and not _is_label_obviously_mismatched(mid_l, lbl_l):
        return lbl_s
    if mid_s:
        return mid_s
    if lbl_s:
        return lbl_s
    return default_unknown
