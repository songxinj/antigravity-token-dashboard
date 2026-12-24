#!/usr/bin/env python3
"""Read-only Antigravity token usage collector CLI & public compatibility facade.

Delegates core implementation to the modular `collector/` subpackages:
  - `collector.core`:    constants, records, model normalization, Protobuf & SQLite RO I/O
  - `collector.ingest`:  live discovery, metadata, native SQLite steps, transcript & cache
  - `collector.storage`: atomic snapshot publication, tree/context stats & SQLite v3 builder
  - `collector.queries`: read-only SQLite3 query engine (overview, pagination, drawer, CSV)
  - `collector/*.py`:    backward-compatible module facades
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
    normalize_http_query_params,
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
        help=f"Output directory for dashboard.sqlite and incremental cache (default: {default_out})",
    )
    parser.add_argument(
        "--full",
        "--no-cache",
        dest="full",
        action="store_true",
        help="Force a full cold scan ignoring existing incremental cache (and refresh cache).",
    )
    parser.add_argument(
        "--allow-missing-default-root",
        dest="allow_missing_default_root",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    return parser.parse_args(argv)


def _expand_tilde_safe(raw: str | Path) -> Path:
    text = os.fspath(raw)
    if not text.startswith("~"):
        return Path(text)
    return Path(os.path.expanduser(text))


def _is_default_cli_root(raw_root: str) -> bool:
    given_exp = _expand_tilde_safe(raw_root)
    default_exp = _expand_tilde_safe("~/.gemini/antigravity")
    if str(given_exp).startswith("~") or str(default_exp).startswith("~"):
        return os.path.normcase(str(given_exp)) == os.path.normcase(str(default_exp))
    try:
        return os.path.normcase(str(given_exp.resolve())) == os.path.normcase(str(default_exp.resolve()))
    except (OSError, RuntimeError):
        return False


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    args = parse_args(argv)
    if sys.stdout is not None:
        mode_label = "全量扫描" if args.full else "增量扫描"
        print(f"[信息] 正在扫描本地会话数据（{mode_label}: {args.root}）...", flush=True)
    try:
        run_collect(
            root=args.root,
            out=args.out,
            verbose=True,
            use_cache=not args.full,
        )
    except FileNotFoundError as exc:
        if getattr(args, "allow_missing_default_root", False) and _is_default_cli_root(args.root):
            if sys.stdout is not None:
                print(
                    "[提示] 暂未检测到本地 Antigravity 会话目录（~/.gemini/antigravity*），"
                    "跳过初始采集并以空面板模式启动服务。",
                    flush=True,
                )
            return 0
        log_stderr(f"[错误] 采集失败: {exc}")
        return 1
    except Exception as exc:
        log_stderr(f"[错误] 采集失败: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
