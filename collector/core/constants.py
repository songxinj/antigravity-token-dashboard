"""Static constants, Protobuf field tags, and canonical model lookup tables."""

from __future__ import annotations

import re

TOKEN_FIELDS = ("input_tokens", "cache_read_tokens", "output_tokens")
SIBLING_DIR_NAMES = ("antigravity-ide", "antigravity-cli")

WIN_DRIVE_URI_RE = re.compile(r"^[A-Za-z](?:%3A|:)")
PLACEHOLDER_MODEL_RE = re.compile(r"^MODEL_PLACEHOLDER_M(\d+)$", re.IGNORECASE)

TIER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("XHigh", re.compile(r"\bxhigh\b", re.IGNORECASE)),
    ("High", re.compile(r"\bhigh\b", re.IGNORECASE)),
    ("Medium", re.compile(r"\bmedium\b", re.IGNORECASE)),
    ("Low", re.compile(r"\blow\b", re.IGNORECASE)),
)

GEMINI_SUBFAMILIES = ("hydrogen", "neon", "argon", "carbon", "helium")

NO_WORKSPACE_LABEL = "(无工作区)"
CONTEXT_COMPACTION_MODEL = "Context Compaction"
LEGACY_UNRECORDED_MODEL = "未记录模型 (旧日志)"
UNKNOWN_MODEL = "未知模型"

LOW_QUALITY_TITLE_PREFIXES = ("/", "已启动", "正在", "已完成")
MAX_PREVIEW_TITLE_LEN = 80
MAX_FALLBACK_TITLE_LEN = 60
MAX_CACHED_FIRST_USER_LEN = 512
MAX_FIRST_USER_EXTRACT_LEN = 8192

MIN_DUR_SEC = 1
MAX_DUR_SEC = 600
NATIVE_MIN_DUR_SEC = 0.1
NATIVE_MAX_DUR_SEC = 600.0
MAX_PROTO_BLOB_BYTES = 64 * 1024 * 1024
MAX_STEP_META_BYTES = 64 * 1024
MAX_TOOL_META_BYTES = 4 * 1024 * 1024
TOOL_MAX_DUR_SEC = 3600.0
MAX_TRANSCRIPT_STEP_GAP = 2
MAX_TRANSCRIPT_INTER_TOOL_SEC = 5.0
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
SQLITE_SOURCE_TIMEOUT_SEC = 0.5
TRANSCRIPT_READ_CHUNK_BYTES = 512 * 1024
TRANSCRIPT_WHOLE_READ_LIMIT = 16 * 1024 * 1024

CACHE_SCHEMA_VERSION = 13
CACHE_FILENAME = ".collect_cache.json"
CACHE_DB_FILENAME = ".collect_cache.sqlite"
CACHE_DB_SCHEMA_VERSION = 1
DB_SCHEMA_VERSION = 4
DB_FILENAME = "dashboard.sqlite"
PACKED_MAX_MODEL_IDX = 4096
PACKED_MAX_ROOT_IDX = 16_777_216
SQLITE_RO_RETRY_ATTEMPTS = 6
SQLITE_RO_RETRY_BASE_DELAY = 0.03
DEFAULT_COLLECT_LOCK_TIMEOUT_SEC = 180.0
FULL_COLLECT_LOCK_TIMEOUT_SEC = 300.0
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
TERMINAL_STEP_STATUSES = frozenset((
    STEP_STATUS_DONE,
    STEP_STATUS_SUPERSEDED,
    STEP_STATUS_CANCELLED,
    STEP_STATUS_ERROR,
))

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
    "gemini-helium-xhigh": "Gemini Helium (XHigh)",
    "gemini-helium-high": "Gemini Helium (High)",
    "gemini-helium-medium": "Gemini Helium (Medium)",
    "gemini-helium-low": "Gemini Helium (Low)",
    "gemini-4-helium-xhigh": "Gemini Helium (XHigh)",
    "gemini-4-helium-high": "Gemini Helium (High)",
    "gemini-4-helium-medium": "Gemini Helium (Medium)",
    "gemini-4-helium-low": "Gemini Helium (Low)",
    "gemini-pro-orchestrator": "Orchestrator (Carbon)",
    "gemini-pro-orchestrator-g1-pro": "Orchestrator (Argon)",
    "gemini-pro-orchestrator-neon": "Orchestrator (Neon)",
    "gemini-pro-default": "Gemini 3.1 Pro (High)",
    "claude-sonnet-4-6": "Claude Sonnet 4.6 (Thinking)",
    "claude-sonnet-4-6-thinking": "Claude Sonnet 4.6 (Thinking)",
    "claude-opus-4-6": "Claude Opus 4.6 (Thinking)",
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
    "gemini-helium": ("Gemini Helium", "High", ("XHigh", "High", "Medium", "Low")),
    "gemini-4-helium": ("Gemini Helium", "High", ("XHigh", "High", "Medium", "Low")),
}

WANTED_GEN_TOP_FIELDS = frozenset((PB_GEN_WRAPPED, PB_GEN_STREAM_ERROR))
MERGE_GEN_TOP_FIELDS = frozenset((PB_GEN_WRAPPED,))

WANTED_GEN_WRAPPED_FIELDS = frozenset((
    PB_WRAPPED_MODEL_ENUM, PB_WRAPPED_USAGE, PB_WRAPPED_TIMING_CTX, PB_WRAPPED_TTFT,
    PB_WRAPPED_STREAM_DUR, PB_WRAPPED_ERROR_INFO, PB_WRAPPED_MODEL_ID, PB_WRAPPED_MODEL_LABEL,
))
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
