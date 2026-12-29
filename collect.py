#!/usr/bin/env python3
"""Read-only Antigravity token usage collector CLI & lazy public compatibility facade.

Delegates core implementation on demand to the modular `collector/` subpackages:
  - `collector.core`:    constants, records, model normalization, Protobuf & SQLite RO I/O
  - `collector.ingest`:  live discovery, metadata, native SQLite steps, transcript & cache
  - `collector.storage`: atomic snapshot publication, tree/context stats & SQLite v3 builder
  - `collector.queries`: read-only SQLite3 query engine (overview, pagination, drawer)
  - `collector/*.py`:    backward-compatible module facades
"""

from __future__ import annotations

import argparse
import importlib
import os
import sys
from pathlib import Path
from typing import Any

_BASE_DIR = Path(__file__).resolve().parent
if str(_BASE_DIR) not in sys.path:
    sys.path.insert(0, str(_BASE_DIR))

_LAZY_SUBMODULE_EXPORTS: dict[str, str] = {
    # collector.cache
    "_build_conv_fingerprint": "collector.cache",
    "_build_metadata_fingerprint": "collector.cache",
    "_build_outputs_fingerprint": "collector.cache",
    "_cache_entry_to_extracted": "collector.cache",
    "_extracted_to_cache_entry": "collector.cache",
    "_replace_with_retry": "collector.cache",
    # collector.metadata
    "_is_low_quality_main_title": "collector.metadata",
    "_parse_iso_epoch_sec": "collector.metadata",
    "_read_single_summaries_db": "collector.metadata",
    "clean_prompt_text": "collector.metadata",
    "extract_fallback_title": "collector.metadata",
    "find_root_ancestor": "collector.metadata",
    "is_true_subagent": "collector.metadata",
    "iter_source_roots": "collector.metadata",
    "parse_datetime_utc": "collector.metadata",
    "resolve_subagent_workspace": "collector.metadata",
    # collector.models
    "FAMILY_BASE_MAP": "collector.models",
    "MAX_CACHED_FIRST_USER_LEN": "collector.models",
    "MAX_CTX_LIMIT_TOKENS": "collector.models",
    "MAX_VALID_EPOCH_SEC": "collector.models",
    "MIN_COMPACTION_TOKENS": "collector.models",
    "MIN_CTX_LIMIT_TOKENS": "collector.models",
    "MIN_VALID_EPOCH_SEC": "collector.models",
    "NO_WORKSPACE_LABEL": "collector.models",
    "SQLITE_RETRY_ATTEMPTS": "collector.models",
    "WANTED_GEN_TOP_FIELDS": "collector.models",
    "WANTED_GEN_USAGE_FIELDS": "collector.models",
    "WANTED_GEN_W9_FIELDS": "collector.models",
    "WANTED_GEN_WRAPPED_FIELDS": "collector.models",
    "WANTED_STEP_META_FIELDS": "collector.models",
    "configure_stdio": "collector.models",
    "has_valid_tokens": "collector.models",
    "log_stderr": "collector.models",
    "safe_nonneg_int": "collector.models",
    "safe_print": "collector.models",
    # collector.pipeline
    "percentile_linear": "collector.pipeline",
    "run_collect": "collector.pipeline",
    # collector.proto
    "decode_proto_str": "collector.proto",
    "extract_step_indices": "collector.proto",
    "read_varint": "collector.proto",
    "to_signed_int64": "collector.proto",
    # collector.query
    "normalize_http_query_params": "collector.query",
    "query_conversations": "collector.query",
    "query_heatmap": "collector.query",
    "query_overview": "collector.query",
    # collector.sources
    "_collect_transcript_raw_with_compactions": "collector.sources",
    "_connect_sqlite_ro_with_retry": "collector.sources",
    "_db_candidate_sort_key": "collector.sources",
    "_extract_single_conversation": "collector.sources",
    "_file_contains_token_bytes": "collector.sources",
    "_is_real_db_compaction": "collector.sources",
    "_is_real_transcript_compaction": "collector.sources",
    "_pick_nearest_step_ts": "collector.sources",
    "_resolve_transcript_for_conv": "collector.sources",
    "_scan_transcript_checkpoints_and_user_full": "collector.sources",
    "_stat_file_pair": "collector.sources",
    "collect_checkpoint_records": "collector.sources",
    "extract_first_user_content_from_transcript": "collector.sources",
}


def __getattr__(name: str) -> Any:
    mod_name = _LAZY_SUBMODULE_EXPORTS.get(name)
    if mod_name is not None:
        mod = importlib.import_module(mod_name)
        if hasattr(mod, name):
            return getattr(mod, name)
    collector_pkg = importlib.import_module("collector")
    if hasattr(collector_pkg, name):
        return getattr(collector_pkg, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    collector_pkg = importlib.import_module("collector")
    names = set(globals().keys()) | set(_LAZY_SUBMODULE_EXPORTS.keys()) | set(getattr(collector_pkg, "__all__", ()))
    return sorted(names)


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
    mod = sys.modules[__name__]
    getattr(mod, "configure_stdio")()
    args = parse_args(argv)
    mode_label = "全量扫描" if args.full else "增量扫描"
    getattr(mod, "safe_print")(f"[信息] 正在扫描本地会话数据（{mode_label}: {args.root}）...", flush=True)
    try:
        getattr(mod, "run_collect")(
            root=args.root,
            out=args.out,
            verbose=True,
            use_cache=not args.full,
        )
    except FileNotFoundError as exc:
        if getattr(args, "allow_missing_default_root", False) and _is_default_cli_root(args.root):
            getattr(mod, "safe_print")(
                "[提示] 暂未检测到本地 Antigravity 会话目录（~/.gemini/antigravity*），"
                "跳过初始采集并以空面板模式启动服务。",
                flush=True,
            )
            return 0
        getattr(mod, "log_stderr")(f"[错误] 采集失败: {exc}")
        return 1
    except Exception as exc:
        getattr(mod, "log_stderr")(f"[错误] 采集失败: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
