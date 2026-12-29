"""Compact serialization and hydration codec for `.collect_cache.json` entries."""

from __future__ import annotations

from typing import Any, NamedTuple

from collector.core.constants import KIND_REGULAR, MAX_CACHED_FIRST_USER_LEN
from collector.core.records import ExtractedConversation, RawRecord, RawToolCall, safe_nonneg_int
from collector.ingest.titles import clean_prompt_text


class LoadedCacheDoc(NamedTuple):
    entries: dict[str, dict[str, Any]]
    meta_fp: list[Any] | None
    outputs_fp: list[int] | None
    last_stats: dict[str, Any] | None
    swarm_cache: dict[str, list[Any]] | None = None
    valid: bool = False


def _truncate_first_user_for_cache(first_user_content: str | None) -> tuple[str | None, int]:
    """Clean and bound first_user_content while returning its untruncated cleaned length."""
    if not isinstance(first_user_content, str) or not first_user_content.strip():
        return None, 0
    cleaned = clean_prompt_text(first_user_content, max_len=None)
    if not cleaned:
        return None, 0
    return cleaned[:MAX_CACHED_FIRST_USER_LEN], len(cleaned)


def _hydrate_records_list(
    raw_list: list[Any],
    models_list: list[str],
) -> list[RawRecord] | None:
    raw_records: list[RawRecord] = []
    for r in raw_list:
        m_ref = r[1]
        if not isinstance(m_ref, int) or isinstance(m_ref, bool) or not (0 <= m_ref < len(models_list)):
            return None
        raw_records.append(
            RawRecord(
                int(r[0]),
                models_list[m_ref],
                int(r[2]),
                int(r[3]),
                int(r[4]),
                r[5],
                int(r[6]) if len(r) >= 7 else KIND_REGULAR,
                float(r[7]) if len(r) >= 8 else 0.0,
            )
        )
    return raw_records


def _hydrate_tools_list(
    raw_tools_list: Any,
    tool_table: Any,
    models_list: list[str],
) -> list[RawToolCall] | None:
    if not isinstance(raw_tools_list, list) or not raw_tools_list:
        return []
    if not isinstance(tool_table, list):
        return None
    tools_list = [str(t) for t in tool_table]
    raw_tools: list[RawToolCall] = []
    for tc in raw_tools_list:
        m_ref, t_ref = tc[1], tc[2]
        if not isinstance(m_ref, int) or isinstance(m_ref, bool) or not (0 <= m_ref < len(models_list)):
            return None
        if not isinstance(t_ref, int) or isinstance(t_ref, bool) or not (0 <= t_ref < len(tools_list)):
            return None
        raw_tools.append(
            RawToolCall(
                int(tc[0]),
                models_list[m_ref],
                tools_list[t_ref],
                float(tc[3]),
                int(tc[4]),
                int(tc[5]) if len(tc) >= 6 else 0,
                int(tc[6]) if len(tc) >= 7 else 0,
                int(tc[7]) if len(tc) >= 8 else 0,
            )
        )
    return raw_tools


def _hydrate_model_ctx_limits(raw_map: Any) -> dict[str, int] | None:
    if not isinstance(raw_map, dict) or not raw_map:
        return None
    out: dict[str, int] = {}
    for k, v in raw_map.items():
        lim = safe_nonneg_int(v)
        if isinstance(k, str) and k and lim > 0:
            out[k] = lim
    return out or None


def _cache_entry_to_extracted(conv_id: str, entry: dict[str, Any]) -> ExtractedConversation | None:
    """Hydrate a compact cache entry back into an ExtractedConversation."""
    if "step_models" in entry:
        return None
    try:
        raw_list = entry.get("raw_records")
        if not isinstance(raw_list, list):
            return None
        model_table = entry.get("models")
        if raw_list and not isinstance(model_table, list):
            return None
        models_list = [str(m) for m in model_table] if isinstance(model_table, list) else []

        raw_records = _hydrate_records_list(raw_list, models_list)
        if raw_records is None:
            return None
        raw_tools = _hydrate_tools_list(entry.get("raw_tools"), entry.get("tools"), models_list)
        if raw_tools is None:
            return None

        first_user = entry.get("first_user_content")
        if first_user is not None and not isinstance(first_user, str):
            first_user = None
        clean_len = safe_nonneg_int(entry.get("first_user_len"))
        if clean_len == 0 and isinstance(first_user, str):
            clean_len = len(first_user)

        return ExtractedConversation(
            conv_id=conv_id,
            source_kind=str(entry.get("source_kind") or "empty"),
            raw_records=raw_records,
            user_msgs=int(entry.get("user_msgs") or 0),
            first_user_content=first_user,
            step_models={},
            default_enum=int(entry.get("default_enum") or 0),
            first_user_checked=bool(entry.get("first_user_checked")),
            cacheable=True,
            used_meta_ts=bool(entry.get("used_meta_ts")),
            ctx_limit=safe_nonneg_int(entry.get("ctx_limit")),
            compactions=safe_nonneg_int(entry.get("compactions")),
            raw_tools=raw_tools,
            model_ctx_limits=_hydrate_model_ctx_limits(entry.get("model_ctx_limits")),
            first_user_clean_len=clean_len,
        )
    except (IndexError, KeyError, TypeError, ValueError, OverflowError):
        return None


def _intern_str(val: str, table: list[str], idx_map: dict[str, int]) -> int:
    idx = idx_map.get(val)
    if idx is None:
        idx = len(table)
        idx_map[val] = idx
        table.append(val)
    return idx


def _build_compact_tables(
    extracted: ExtractedConversation,
) -> tuple[list[str], list[list[Any]], list[str], list[list[Any]]]:
    model_table: list[str] = []
    model_idx_map: dict[str, int] = {}
    compact_records = [
        [r.ts, _intern_str(r.model, model_table, model_idx_map), r.inp, r.cache_read, r.out, r.dur_s, r.kind, r.ttft_s]
        for r in extracted.raw_records
    ]
    tool_table: list[str] = []
    tool_idx_map: dict[str, int] = {}
    compact_tools = [
        [
            tc.ts,
            _intern_str(tc.model, model_table, model_idx_map),
            _intern_str(tc.tool, tool_table, tool_idx_map),
            tc.dur_s,
            tc.status,
            tc.inp,
            tc.cache_read,
            tc.out,
        ]
        for tc in extracted.raw_tools
    ]
    return model_table, compact_records, tool_table, compact_tools


def _extracted_to_cache_entry(
    fp: list[Any],
    extracted: ExtractedConversation,
    *,
    fallback_meta_ts: int = 0,
) -> dict[str, Any]:
    """Serialize an ExtractedConversation into a compact string-indexed cache entry."""
    model_table, compact_records, tool_table, compact_tools = _build_compact_tables(extracted)
    trunc_first, computed_len = _truncate_first_user_for_cache(extracted.first_user_content)
    eff_clean_len = max(computed_len, int(getattr(extracted, "first_user_clean_len", 0) or 0))
    entry: dict[str, Any] = {
        "fp": fp,
        "fallback_meta_ts": fallback_meta_ts,
        "used_meta_ts": extracted.used_meta_ts,
        "source_kind": extracted.source_kind,
        "user_msgs": extracted.user_msgs,
        "first_user_content": trunc_first,
        "first_user_len": eff_clean_len,
        "first_user_checked": extracted.first_user_checked,
        "default_enum": extracted.default_enum,
        "ctx_limit": extracted.ctx_limit,
        "compactions": extracted.compactions,
        "models": model_table,
        "raw_records": compact_records,
        "tools": tool_table,
        "raw_tools": compact_tools,
    }
    if extracted.model_ctx_limits:
        entry["model_ctx_limits"] = dict(extracted.model_ctx_limits)
    return entry
