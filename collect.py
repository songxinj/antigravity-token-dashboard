#!/usr/bin/env python3
"""Read-only Antigravity token usage collector CLI & public compatibility facade.

Delegates core implementation to the modular `collector/` package:
  - `collector.models`:       constants, NamedTuples, timestamp bounds & model normalization
  - `collector.proto`:        strict single-pass signed-int64-safe Protobuf wire parser
  - `collector.sqlite_utils`: shared read-only SQLite retries, fsync & cross-process file lock
  - `collector.metadata`:     workspace URI parsing, disambiguation, summaries DB & subagents
  - `collector.discovery`:    live os.stat() discovery for DBs, transcripts & Swarm titles
  - `collector.transcript`:   streaming JSONL checkpoint scanner & rewind-safe fallback
  - `collector.native_db`:    native SQLite reader (steps 14/15/23/85) & compaction dedup
  - `collector.sources`:      per-conversation extraction orchestrator
  - `collector.cache`:        versioned compact incremental cache & fast-path
  - `collector.db_aggregate`: conversation tree, D1/D2/D3/D7 context & workspace aggregation
  - `collector.db`:           atomic SQLite3 schema v3 builder (`data/dashboard.sqlite`)
  - `collector.outputs`:      summary stats & atomic JSON/JS output writers
  - `collector.pipeline`:     payload assembly & locked atomic `run_collect`
  - `collector.query`:        read-only SQLite3 query engine (overview, pagination, drawer, CSV)
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

_BASE_DIR = Path(__file__).resolve().parent
if str(_BASE_DIR) not in sys.path:
    sys.path.insert(0, str(_BASE_DIR))

from collector import *  # noqa: F401, F403, E402
from collector.cache import (  # noqa: F401, E402
    _build_conv_fingerprint,
    _build_metadata_fingerprint,
    _build_outputs_fingerprint,
    _cache_entry_to_extracted,
    _extracted_to_cache_entry,
    _replace_with_retry,
)
from collector.metadata import (  # noqa: F401, E402
    _is_low_quality_main_title,
    _parse_iso_epoch_sec,
    _read_single_summaries_db,
    clean_prompt_text,
    extract_fallback_title,
    find_root_ancestor,
    is_true_subagent,
    iter_source_roots,
    parse_datetime_utc,
    resolve_subagent_workspace,
)
from collector.models import (  # noqa: F401, E402
    FAMILY_BASE_MAP,
    MAX_CACHED_FIRST_USER_LEN,
    MAX_CTX_LIMIT_TOKENS,
    MAX_VALID_EPOCH_SEC,
    MIN_COMPACTION_TOKENS,
    MIN_CTX_LIMIT_TOKENS,
    MIN_VALID_EPOCH_SEC,
    NO_WORKSPACE_LABEL,
    SQLITE_RETRY_ATTEMPTS,
    WANTED_GEN_TOP_FIELDS,
    WANTED_GEN_USAGE_FIELDS,
    WANTED_GEN_W9_FIELDS,
    WANTED_GEN_WRAPPED_FIELDS,
    WANTED_STEP_META_FIELDS,
    configure_stdio,
    has_valid_tokens,
    log_stderr,
    safe_nonneg_int,
)
from collector.pipeline import (  # noqa: F401, E402
    _escape_json_for_js,
    percentile_linear,
    run_collect,
)
from collector.proto import (  # noqa: F401, E402
    decode_proto_str,
    extract_step_indices,
    read_varint,
    to_signed_int64,
)
from collector.query import (  # noqa: F401, E402
    query_conversations,
    query_overview,
)
from collector.sources import (  # noqa: F401, E402
    _collect_transcript_raw_with_compactions,
    _connect_sqlite_ro_with_retry,
    _db_candidate_sort_key,
    _extract_single_conversation,
    _file_contains_token_bytes,
    _is_real_db_compaction,
    _is_real_transcript_compaction,
    _pick_nearest_step_ts,
    _resolve_transcript_for_conv,
    _scan_transcript_checkpoints_and_user_full,
    _stat_file_pair,
    collect_checkpoint_records,
    extract_first_user_content_from_transcript,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for source root, output directory, and cache control."""
    default_root = os.path.expanduser("~/.gemini/antigravity")
    default_out = str(_BASE_DIR / "data")

    parser = argparse.ArgumentParser(
        description="Read-only Antigravity conversation token usage collector."
    )
    parser.add_argument(
        "--root",
        default=default_root,
        help=f"Antigravity data root directory (default: {default_root})",
    )
    parser.add_argument(
        "--out",
        default=default_out,
        help=f"Output directory for data.js and data.json (default: {default_out})",
    )
    parser.add_argument(
        "--full",
        "--no-cache",
        dest="full",
        action="store_true",
        help="Force a full cold scan ignoring existing incremental cache (and refresh cache).",
    )
    parser.add_argument(
        "--no-offline",
        "--sqlite-only",
        dest="no_offline",
        action="store_true",
        help="Skip writing offline data.js / data.json bundles and only update dashboard.sqlite.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    args = parse_args(argv)
    try:
        run_collect(
            root=args.root,
            out=args.out,
            verbose=True,
            use_cache=not args.full,
            write_offline=not args.no_offline,
        )
    except Exception as exc:
        log_stderr(f"[错误] 采集失败: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
