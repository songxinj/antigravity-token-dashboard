"""Synthetic Protobuf encoders and SQLite fixture builders for collector tests."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import tests.helpers  # noqa: F401
import collect  # noqa: E402


def enc_varint(value: int) -> bytes:
    if value < 0:
        value &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def enc_field_varint(fn: int, value: int) -> bytes:
    return enc_varint((fn << 3) | 0) + enc_varint(value)


def enc_field_bytes(fn: int, data: bytes) -> bytes:
    return enc_varint((fn << 3) | 2) + enc_varint(len(data)) + data


def enc_timestamp(sec: int) -> bytes:
    return enc_field_varint(1, sec)


def enc_duration(sec: int, nanos: int = 0) -> bytes:
    buf = enc_field_varint(1, sec)
    if nanos:
        buf += enc_field_varint(2, nanos)
    return buf


def build_gen_blob(
    *,
    model_enum: int = 1318,
    mid: str = "gemini-3.8-flash",
    lbl: str = "Gemini 3.8 Flash (High)",
    inp: int = 1000,
    cache_read: int = 500,
    out: int = 200,
    emb_ts: int | None = 1795000000,
    ctx_limit: int | None = None,
    step_indices: list[int] | None = None,
    packed_steps: bool = True,
    ttft_sec: int = 1,
    stream_sec: int = 2,
    stream_err: bool = False,
) -> bytes:
    usage = (
        enc_field_varint(1, model_enum)
        + enc_field_varint(2, inp)
        + enc_field_varint(3, out)
        + enc_field_varint(5, cache_read)
    )
    wrapped = (
        enc_field_varint(3, model_enum)
        + enc_field_bytes(4, usage)
        + (enc_field_bytes(19, mid.encode("utf-8")) if mid else b"")
        + (enc_field_bytes(21, lbl.encode("utf-8")) if lbl else b"")
    )
    tb = b""
    if emb_ts is not None:
        tb += enc_field_bytes(4, enc_timestamp(emb_ts))
    if ctx_limit is not None:
        t10 = enc_field_varint(1, inp + cache_read) + enc_field_varint(4, ctx_limit)
        tb += enc_field_bytes(10, t10)
    if tb:
        wrapped += enc_field_bytes(9, tb)
    if ttft_sec:
        wrapped += enc_field_bytes(11, enc_duration(ttft_sec))
    if stream_sec:
        wrapped += enc_field_bytes(12, enc_duration(stream_sec))
    if stream_err:
        wrapped += enc_field_bytes(17, enc_field_varint(3, 1))

    top = enc_field_bytes(1, wrapped)
    if step_indices:
        if packed_steps:
            top += enc_field_bytes(2, b"".join(enc_varint(i) for i in step_indices))
        else:
            for i in step_indices:
                top += enc_field_varint(2, i)
    return top


def enc_checkpoint_meta(
    *,
    ts: int = 1795000000,
    model_enum: int = 1535,
    inp: int = 0,
    cache_read: int = 0,
    out: int = 0,
) -> bytes:
    buf = enc_field_bytes(1, enc_timestamp(ts))
    if inp or cache_read or out:
        usage = (
            enc_field_varint(1, model_enum)
            + enc_field_varint(2, inp)
            + enc_field_varint(3, out)
            + enc_field_varint(5, cache_read)
        )
        buf += enc_field_bytes(9, usage)
    return buf


def enc_tool_step_meta(
    tool_name: str,
    *,
    start_ts: int = 1795000010,
    end_ts: int = 1795000012,
    model_enum: int = 0,
) -> bytes:
    """Build synthetic native `steps.metadata` Protobuf blob for a tool call step."""
    tool_sub = enc_field_bytes(collect.PB_TOOL_CALL_NAME, tool_name.encode("utf-8"))
    buf = (
        enc_field_bytes(collect.PB_STEP_CREATED_TS, enc_timestamp(start_ts))
        + enc_field_bytes(collect.PB_STEP_STARTED_TS, enc_timestamp(start_ts))
        + enc_field_bytes(collect.PB_STEP_ALT_TS_8, enc_timestamp(end_ts))
        + enc_field_bytes(collect.PB_STEP_TOOL_CALL, tool_sub)
    )
    if model_enum > 0:
        buf += enc_field_varint(collect.PB_STEP_MODEL_ENUM, model_enum)
    return buf


def create_conv_db(
    db_path: Path,
    *,
    steps: list[tuple[int, int, int, bytes | None]] | None = None,
    step_payloads: dict[int, bytes] | None = None,
    gen_blobs: list[bytes] | None = None,
) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    try:
        if step_payloads is not None:
            conn.execute(
                "CREATE TABLE steps ("
                "idx INTEGER PRIMARY KEY, step_type INTEGER NOT NULL, "
                "status INTEGER NOT NULL, metadata BLOB, step_payload BLOB)"
            )
            for idx, stype, status, mblob in (steps or []):
                conn.execute(
                    "INSERT INTO steps (idx, step_type, status, metadata, step_payload) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (idx, stype, status, mblob, step_payloads.get(idx)),
                )
        else:
            conn.execute(
                "CREATE TABLE steps ("
                "idx INTEGER PRIMARY KEY, step_type INTEGER NOT NULL, "
                "status INTEGER NOT NULL, metadata BLOB)"
            )
            for idx, stype, status, mblob in (steps or []):
                conn.execute(
                    "INSERT INTO steps (idx, step_type, status, metadata) VALUES (?, ?, ?, ?)",
                    (idx, stype, status, mblob),
                )
        conn.execute("CREATE TABLE gen_metadata (idx INTEGER PRIMARY KEY, data BLOB)")
        for g_idx, blob in enumerate(gen_blobs or []):
            conn.execute("INSERT INTO gen_metadata (idx, data) VALUES (?, ?)", (g_idx, blob))
        conn.commit()
    finally:
        conn.close()


def create_summaries_db(
    db_path: Path,
    rows: list[tuple[str, str, str, str, str, str, str]],
    parents: list[tuple[str, str]] | None = None,
    *,
    include_preview: bool = True,
) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        if include_preview:
            conn.execute(
                "CREATE TABLE conversation_summaries ("
                "conversation_id TEXT PRIMARY KEY, title TEXT, preview TEXT, "
                "last_modified_time TEXT, workspace_uris TEXT, agent_name TEXT, "
                "parent_conversation_id TEXT)"
            )
            for row in rows:
                conn.execute(
                    "INSERT INTO conversation_summaries VALUES (?, ?, ?, ?, ?, ?, ?)",
                    row,
                )
        else:
            conn.execute(
                "CREATE TABLE conversation_summaries ("
                "conversation_id TEXT PRIMARY KEY, title TEXT, "
                "last_modified_time TEXT, workspace_uris TEXT, agent_name TEXT, "
                "parent_conversation_id TEXT)"
            )
            for cid, title, _preview, last_mod, ws_uris, agent, parent in rows:
                conn.execute(
                    "INSERT INTO conversation_summaries VALUES (?, ?, ?, ?, ?, ?)",
                    (cid, title, last_mod, ws_uris, agent, parent),
                )
        if parents is not None:
            conn.execute(
                "CREATE TABLE conversation_parents (conversation_id TEXT PRIMARY KEY, parent_id TEXT)"
            )
            for cid, pid in parents:
                conn.execute("INSERT INTO conversation_parents VALUES (?, ?)", (cid, pid))
        conn.commit()
    finally:
        conn.close()


def write_jsonl(path: Path, entries: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in entries) + "\n", encoding="utf-8")
