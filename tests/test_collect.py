#!/usr/bin/env python3
"""Unit tests for collect.py (models, titles, protobuf, rewind dedup, cache, fallback)."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import collect  # noqa: E402


# ---------------------------------------------------------------------------
# Protobuf Wire Encoding Helpers for Synthetic Test Fixtures
# ---------------------------------------------------------------------------


def _enc_varint(value: int) -> bytes:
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


def _enc_field_varint(fn: int, value: int) -> bytes:
    return _enc_varint((fn << 3) | 0) + _enc_varint(value)


def _enc_field_bytes(fn: int, data: bytes) -> bytes:
    return _enc_varint((fn << 3) | 2) + _enc_varint(len(data)) + data


def _enc_timestamp(sec: int) -> bytes:
    return _enc_field_varint(1, sec)


def _enc_duration(sec: int, nanos: int = 0) -> bytes:
    buf = _enc_field_varint(1, sec)
    if nanos:
        buf += _enc_field_varint(2, nanos)
    return buf


def _build_gen_blob(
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
        _enc_field_varint(1, model_enum)
        + _enc_field_varint(2, inp)
        + _enc_field_varint(3, out)
        + _enc_field_varint(5, cache_read)
    )
    wrapped = (
        _enc_field_varint(3, model_enum)
        + _enc_field_bytes(4, usage)
        + (_enc_field_bytes(19, mid.encode("utf-8")) if mid else b"")
        + (_enc_field_bytes(21, lbl.encode("utf-8")) if lbl else b"")
    )
    tb = b""
    if emb_ts is not None:
        t4 = _enc_timestamp(emb_ts)
        tb += _enc_field_bytes(4, t4)
    if ctx_limit is not None:
        t10 = _enc_field_varint(1, inp + cache_read) + _enc_field_varint(4, ctx_limit)
        tb += _enc_field_bytes(10, t10)
    if tb:
        wrapped += _enc_field_bytes(9, tb)
    if ttft_sec:
        wrapped += _enc_field_bytes(11, _enc_duration(ttft_sec))
    if stream_sec:
        wrapped += _enc_field_bytes(12, _enc_duration(stream_sec))
    if stream_err:
        wrapped += _enc_field_bytes(17, _enc_field_varint(3, 1))

    top = _enc_field_bytes(1, wrapped)
    if step_indices:
        if packed_steps:
            packed = b"".join(_enc_varint(i) for i in step_indices)
            top += _enc_field_bytes(2, packed)
        else:
            for i in step_indices:
                top += _enc_field_varint(2, i)
    return top


def _enc_checkpoint_meta(
    *,
    ts: int = 1795000000,
    model_enum: int = 1535,
    inp: int = 0,
    cache_read: int = 0,
    out: int = 0,
) -> bytes:
    buf = _enc_field_bytes(1, _enc_timestamp(ts))
    if inp or cache_read or out:
        usage = (
            _enc_field_varint(1, model_enum)
            + _enc_field_varint(2, inp)
            + _enc_field_varint(3, out)
            + _enc_field_varint(5, cache_read)
        )
        buf += _enc_field_bytes(9, usage)
    return buf


def _create_conv_db(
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


def _create_summaries_db(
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


# ---------------------------------------------------------------------------
# Test Suites
# ---------------------------------------------------------------------------


class ModelNormalizationTests(unittest.TestCase):
    def test_four_low_models_not_swallowed_into_high(self) -> None:
        cases = [
            ("gemini-4-hydrogen", "Gemini 4 Hydrogen (Low)", 1527, "Gemini 4 Hydrogen (Low)"),
            ("gemini-3.8-flash", "Gemini 3.8 Flash (Low)", 1320, "Gemini 3.8 Flash (Low)"),
            ("gemini-4-neon", "Gemini 4 Neon (Low)", 1534, "Gemini 4 Neon (Low)"),
            ("gemini-4-carbon", "Gemini 4 Carbon (Low)", 1438, "Gemini 4 Carbon (Low)"),
        ]
        for mid, lbl, enum_id, expected in cases:
            with self.subTest(enum_id=enum_id):
                self.assertEqual(collect.normalize_model_name(mid, lbl, enum_id), expected)

    def test_previously_unmapped_models_match_between_db_and_transcript(self) -> None:
        cases = [
            ("claude-sonnet-5-5-low", "Claude Sonnet 5.5 (Low)", 1403, "Claude Sonnet 5.5 (Low)"),
            ("claude-opus-5-5-low", "Claude Opus 5.5 (Low)", 1400, "Claude Opus 5.5 (Low)"),
            ("gpt-oss-120b-medium", "GPT-OSS 120B (Medium)", 342, "GPT-OSS 120B (Medium)"),
            ("gemini-3.8-flash-low", "", 0, "Gemini 3.8 Flash (Low)"),
            ("gemini-4-carbon-low", "", 0, "Gemini 4 Carbon (Low)"),
            ("gemini-4-hydrogen-low", "", 0, "Gemini 4 Hydrogen (Low)"),
            ("gemini-4-neon-low", "", 0, "Gemini 4 Neon (Low)"),
        ]
        for mid, lbl, enum_id, expected in cases:
            with self.subTest(mid=mid):
                # DB path (with enum & label)
                self.assertEqual(collect.normalize_model_name(mid, lbl, enum_id), expected)
                # Transcript path (raw mid only, enum=0, lbl="")
                self.assertEqual(collect.normalize_model_name(mid, "", 0), expected)

    def test_authoritative_enum_not_overridden_by_parent_ui_label(self) -> None:
        # Priority inversion guard: enum_id always wins over mismatched parent UI label.
        self.assertEqual(
            collect.normalize_model_name("gemini-3.8-flash", "Gemini 3.8 Flash (Medium)", 1318),
            "Gemini 3.8 Flash (High)",
        )
        self.assertEqual(
            collect.normalize_model_name("gemini-4-hydrogen", "Gemini 4 Hydrogen (XHigh)", 1525),
            "Gemini 4 Hydrogen (High)",
        )
        self.assertEqual(
            collect.normalize_model_name("gemini-4-neon", "Gemini 4 Neon (Medium)", 1532),
            "Gemini 4 Neon (High)",
        )
        self.assertEqual(
            collect.normalize_model_name(
                "gemini-flash-worker-agy", "Gemini 4 Hydrogen (Orchestrator)", 1669
            ),
            "Gemini Flash Worker",
        )

    def test_placeholder_and_word_boundary_tier_detection(self) -> None:
        self.assertEqual(
            collect.normalize_model_name("MODEL_PLACEHOLDER_M320", "", 0),
            "Gemini 3.8 Flash (Low)",
        )
        # XHigh must match before High when enum_id == 0
        self.assertEqual(
            collect.normalize_model_name("gemini-4-hydrogen", "Gemini 4 Hydrogen (XHigh)", 0),
            "Gemini 4 Hydrogen (XHigh)",
        )
        self.assertEqual(
            collect.normalize_model_name("", "", 0),
            collect.UNKNOWN_MODEL,
        )
        self.assertEqual(
            collect.normalize_model_name("", "", 0, default_unknown=collect.LEGACY_UNRECORDED_MODEL),
            collect.LEGACY_UNRECORDED_MODEL,
        )


class ProtobufAndTimestampTests(unittest.TestCase):
    def test_signed_int64_rejects_negative_duration_and_timestamp(self) -> None:
        neg_dur = _enc_duration(-5, 0)
        self.assertIsNone(collect.parse_duration_sec(neg_dur))

        neg_ts = _enc_timestamp(-10)
        self.assertIsNone(collect.parse_timestamp_sec(neg_ts))

        valid_ts = _enc_timestamp(1795000000)
        self.assertEqual(collect.parse_timestamp_sec(valid_ts), 1795000000)

        far_future_ts = _enc_timestamp(collect.MAX_VALID_EPOCH_SEC + 100)
        self.assertIsNone(collect.parse_timestamp_sec(far_future_ts))

    def test_single_pass_parse_fields_and_repeated_varints(self) -> None:
        blob_packed = _build_gen_blob(step_indices=[3, 7, 11], packed_steps=True)
        fields, idxs = collect.parse_fields_and_repeated_varints(
            blob_packed, wanted=collect.WANTED_GEN_TOP_FIELDS, repeated_field=2
        )
        self.assertIn(1, fields)
        self.assertEqual(idxs, [3, 7, 11])

        blob_rep = _build_gen_blob(step_indices=[2, 9], packed_steps=False)
        _, idxs2 = collect.parse_fields_and_repeated_varints(
            blob_rep, wanted=collect.WANTED_GEN_TOP_FIELDS, repeated_field=2
        )
        self.assertEqual(idxs2, [2, 9])

    def test_timestamp_fallback_prevents_silent_token_drop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "conv1.db"
            # Gen blob has NO emb_ts and NO matching step_indices, and steps has no valid ts
            blob = _build_gen_blob(emb_ts=None, step_indices=[99], inp=400, cache_read=100, out=50)
            _create_conv_db(db_path, steps=[(1, 15, 3, None)], gen_blobs=[blob])

            db_ok, recs, _u, _fu, _sm, _de, used_meta, ctx_lim, comp = collect.collect_native_db_raw(
                db_path,
                "conv1",
                None,
                fallback_meta_ts=1794000123,
            )
            self.assertTrue(db_ok)
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0].ts, 1794000123)
            self.assertTrue(used_meta)
            self.assertEqual(ctx_lim, 0)
            self.assertEqual(comp, 0)

    def test_ctx_limit_extraction_across_model_switches_and_bounds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "conv-switch.db"
            blobs = [
                # Turn 0: Claude Opus 5.5 -> 840K
                _build_gen_blob(
                    model_enum=1402,
                    mid="claude-opus-5-5-high",
                    lbl="Claude Opus 5.5 (High)",
                    emb_ts=1795000010,
                    ctx_limit=840_000,
                ),
                # Turn 1: switched to Gemini 4 Neon -> 512K
                _build_gen_blob(
                    model_enum=1535,
                    mid="gemini-4-neon",
                    lbl="Gemini 4 Neon (XHigh)",
                    emb_ts=1795000020,
                    ctx_limit=512_000,
                ),
                # Turn 2: out-of-bounds tiny (< 1000) and huge (> 100M) / missing limits must be ignored
                _build_gen_blob(
                    model_enum=1535,
                    mid="gemini-4-neon",
                    lbl="Gemini 4 Neon (XHigh)",
                    emb_ts=1795000030,
                    ctx_limit=500,
                ),
                _build_gen_blob(
                    model_enum=1535,
                    mid="gemini-4-neon",
                    lbl="Gemini 4 Neon (XHigh)",
                    emb_ts=1795000040,
                    ctx_limit=200_000_000,
                ),
                _build_gen_blob(
                    model_enum=1535,
                    mid="gemini-4-neon",
                    lbl="Gemini 4 Neon (XHigh)",
                    emb_ts=1795000050,
                    ctx_limit=None,
                ),
            ]
            _create_conv_db(db_path, gen_blobs=blobs)

            db_ok, recs, _u, _fu, _sm, _de, _used, ctx_lim, comp = collect.collect_native_db_raw(
                db_path, "conv-switch", None
            )
            self.assertTrue(db_ok)
            self.assertEqual(len(recs), 5)
            self.assertEqual(ctx_lim, 512_000)
            self.assertEqual(comp, 0)


class TranscriptRewindAndCheckpointTests(unittest.TestCase):
    def test_rewind_preserves_distinct_step_index_and_consistent_user_msgs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tr = Path(tmp) / "transcript.jsonl"
            lines = [
                # Segment 1
                {"type": "USER_INPUT", "step_index": 0, "content": "<USER_REQUEST> 第一次提问"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "created_at": "2026-11-20T10:00:00Z",
                    "model": "claude-sonnet-5-5-low",
                    "input_tokens": 1000,
                    "cache_read_tokens": 0,
                    "output_tokens": 50,
                    "tool_calls": [{"name": "read"}],
                },
                {"type": "GENERIC", "step_index": 2, "created_at": "2026-11-20T10:00:05Z"},
                # Exact duplicate retry of step 1 -> must be collapsed!
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "created_at": "2026-11-20T10:00:00Z",
                    "model": "claude-sonnet-5-5-low",
                    "input_tokens": 1000,
                    "cache_read_tokens": 0,
                    "output_tokens": 50,
                },
                # Rewind branch with DIFFERENT billed tokens on step_index=1 -> must be preserved!
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "created_at": "2026-11-20T10:05:00Z",
                    "model": "gemini-3.8-flash-low",
                    "input_tokens": 2000,
                    "cache_read_tokens": 500,
                    "output_tokens": 80,
                },
                # Model-less legacy PLANNER_RESPONSE -> LEGACY_UNRECORDED_MODEL
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 4,
                    "created_at": "2026-11-20T10:06:00Z",
                    "input_tokens": 300,
                    "cache_read_tokens": 0,
                    "output_tokens": 20,
                },
            ]
            tr.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")

            recs, user_msgs, first_user = collect.collect_transcript_raw(tr)
            self.assertEqual(user_msgs, 1)
            self.assertIn("第一次提问", first_user or "")
            self.assertEqual(len(recs), 3)
            self.assertEqual(recs[0].model, "Claude Sonnet 5.5 (Low)")
            self.assertEqual(recs[0].dur_s, 5)
            self.assertEqual(recs[1].model, "Gemini 3.8 Flash (Low)")
            self.assertEqual(recs[1].inp, 2000)
            self.assertEqual(recs[2].model, collect.LEGACY_UNRECORDED_MODEL)

    def test_single_pass_checkpoint_and_unclosed_user_request(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tr = Path(tmp) / "transcript.jsonl"
            lines = [
                {"type": "USER_INPUT", "step_index": 0, "content": "<USER_REQUEST> 截断未闭合标签的正文内容"},
                {
                    "type": "CHECKPOINT",
                    "step_index": 10,
                    "created_at": "2026-11-20T11:00:00Z",
                    "input_tokens": 1000,
                    "cache_read_tokens": 20000,
                    "output_tokens": 500,
                },
                # Identical retry -> dedup
                {
                    "type": "CHECKPOINT",
                    "step_index": 10,
                    "created_at": "2026-11-20T11:00:00Z",
                    "input_tokens": 1000,
                    "cache_read_tokens": 20000,
                    "output_tokens": 500,
                },
                # Distinct rewind checkpoint on same step_index -> preserved
                {
                    "type": "CHECKPOINT",
                    "step_index": 10,
                    "created_at": "2026-11-20T11:10:00Z",
                    "input_tokens": 1200,
                    "cache_read_tokens": 22000,
                    "output_tokens": 600,
                },
            ]
            tr.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")

            ckpts, first_user = collect.scan_transcript_checkpoints_and_user(tr, need_first_user=True)
            self.assertEqual(len(ckpts), 2)
            self.assertEqual(ckpts[0].model, collect.CONTEXT_COMPACTION_MODEL)
            self.assertEqual(collect.extract_fallback_title("abcd1234", first_user, ""), "截断未闭合标签的正文内容")

    def test_rewind_user_input_colliding_with_generic_step_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tr = Path(tmp) / "transcript.jsonl"
            lines = [
                {"type": "USER_INPUT", "step_index": 0, "content": "第一问", "created_at": "2026-11-20T10:00:00Z"},
                {"type": "GENERIC", "step_index": 2, "created_at": "2026-11-20T10:00:02Z"},
                # Rewound USER_INPUT reusing step_index=2 previously occupied by GENERIC
                {"type": "USER_INPUT", "step_index": 2, "content": "第二问", "created_at": "2026-11-20T10:01:00Z"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 3,
                    "created_at": "2026-11-20T10:01:05Z",
                    "model": "gemini-3.8-flash-high",
                    "input_tokens": 500,
                    "cache_read_tokens": 0,
                    "output_tokens": 50,
                },
            ]
            tr.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
            recs, user_msgs, _ = collect.collect_transcript_raw(tr)
            self.assertEqual(len(recs), 1)
            self.assertEqual(user_msgs, 2)

    def test_truncated_preview_with_ellipsis_superseded_by_swarm_title(self) -> None:
        long_prompt = "这是一个非常非常长的原始用户提示词，超过了八十个字符长度限制所以会被截断并在末尾自动拼接省略号，用于验证 Swarm 干净标题能够正确覆盖它。" * 2
        meta = {"title": "", "preview": long_prompt, "swarm_title": "干净的 Swarm 标题", "agent": ""}
        self.assertEqual(collect.resolve_main_title("conv-ellipsis", meta, long_prompt), "干净的 Swarm 标题")

    def test_connect_sqlite_closes_connection_when_probe_query_fails(self) -> None:
        fake_conn = mock.MagicMock()
        fake_conn.execute.side_effect = sqlite3.OperationalError("database is locked")
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch("collector.sources.sqlite3.connect", return_value=fake_conn),
            mock.patch("collector.sources.time.sleep"),
        ):
            dbp = Path(tmp) / "locked.db"
            dbp.write_bytes(b"")
            with self.assertRaises(sqlite3.OperationalError):
                collect._connect_sqlite_ro_with_retry(dbp)
            self.assertEqual(fake_conn.close.call_count, collect.SQLITE_RETRY_ATTEMPTS)

    def test_real_compaction_counting_dedup_excludes_title_and_captures_zero_status5_and_db_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "conv-comp.db"
            tr_path = base / "transcript.jsonl"

            steps = [
                # step 5: Aug-2026 title-only checkpoint (inp=110, out=6, no <summary>) -> MUST EXCLUDE
                (5, 23, 3, _enc_checkpoint_meta(ts=1795000010, model_enum=1050, inp=110, out=6)),
                # step 100: superseded (status=5) real compaction present in BOTH DB & transcript -> DB real model wins!
                (100, 23, 5, _enc_checkpoint_meta(ts=1795000100, model_enum=1535, inp=500000, out=5000)),
                # step 200: 0-token compaction with <summary> in DB step_payload + transcript -> MUST COUNT ONCE
                (200, 23, 3, _enc_checkpoint_meta(ts=1795000200, model_enum=1535, inp=0, out=0)),
                # step 300: legacy DB-only compaction (enum 1050, absent from transcript) -> MUST EMIT & COUNT
                (300, 23, 3, _enc_checkpoint_meta(ts=1795000300, model_enum=1050, inp=10000, cache_read=240000, out=1500)),
                # step 350: incomplete/in-progress step_type=23 (status=2) -> MUST EXCLUDE
                (350, 23, 2, _enc_checkpoint_meta(ts=1795000350, model_enum=1535, inp=500000, out=1000)),
            ]
            step_payloads = {
                5: b"\x08\x17title only checkpoint without summary",
                100: b"\x08\x17<summary>\n### 1. Task Overview</summary>",
                200: b"\x08\x17<summary>\n### 1. Zero-token summary</summary>",
                300: b"\x08\x17<summary>\n### 1. Legacy DB-only compaction</summary>",
                350: b"\x08\x17<summary>\n### 1. Incomplete</summary>",
            }
            _create_conv_db(
                db_path,
                steps=steps,
                step_payloads=step_payloads,
                gen_blobs=[_build_gen_blob(emb_ts=1795000050, ctx_limit=512_000)],
            )

            tr_lines = [
                # Title checkpoint matching step 5 (0 tokens, no summary/resuming marker) -> EXCLUDE
                {
                    "type": "CHECKPOINT",
                    "step_index": 5,
                    "created_at": "2026-11-20T10:00:10Z",
                    "content": "{{ CHECKPOINT 0 }}\nEarlier parts truncated",
                },
                # Normal compaction matching DB step 100 -> DEDUP (DB real model Gemini 4 Neon wins!)
                {
                    "type": "CHECKPOINT",
                    "step_index": 100,
                    "created_at": "2026-11-20T10:01:40Z",
                    "input_tokens": 500000,
                    "cache_read_tokens": 0,
                    "output_tokens": 5000,
                },
                # Zero-token compaction matching step 200 -> DEDUP with DB step 200
                {
                    "type": "CHECKPOINT",
                    "step_index": 200,
                    "created_at": "2026-11-20T10:03:20Z",
                    "content": "# Resuming from a compaction\nYou are continuing work...",
                },
                # Extra rewound compaction sharing step_index=100 (distinct ts/tokens) -> preserved!
                {
                    "type": "CHECKPOINT",
                    "step_index": 100,
                    "created_at": "2026-11-20T10:05:00Z",
                    "input_tokens": 510000,
                    "cache_read_tokens": 0,
                    "output_tokens": 4500,
                },
            ]
            tr_path.write_text("\n".join(json.dumps(x) for x in tr_lines) + "\n", encoding="utf-8")

            db_ok, recs, _u, _fu, _sm, _de, _used, ctx_lim, comp = collect.collect_native_db_raw(
                db_path, "conv-comp", tr_path
            )
            self.assertTrue(db_ok)
            self.assertEqual(ctx_lim, 512_000)
            # step 100 -> max(db=1, tr=2)=2, step 200 -> max(db=1, tr=1)=1, step 300 -> max(db=1, tr=0)=1 => total 4
            self.assertEqual(comp, 4)
            # Records: 1 gen_metadata + DB step 100 (status=5, real model) + DB step 300 (1050) + rewind tr step 100
            self.assertEqual(len(recs), 4)
            comp_recs = [r for r in recs if r.kind == collect.KIND_COMPACTION]
            self.assertEqual(len(comp_recs), 3)
            self.assertEqual(
                {r.model for r in comp_recs},
                {"Gemini 4 Neon (XHigh)", "Gemini Flash (Compaction)", collect.CONTEXT_COMPACTION_MODEL},
            )

            # Transcript-only fallback path: excludes <1000 title checkpoint, counts token + 0-token compactions
            tr_only = base / "transcript_only.jsonl"
            tr_only_lines = [
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "created_at": "2026-11-20T11:00:00Z",
                    "model": "gemini-4-neon-xhigh",
                    "input_tokens": 10000,
                    "cache_read_tokens": 0,
                    "output_tokens": 100,
                },
                {
                    "type": "CHECKPOINT",
                    "step_index": 5,
                    "created_at": "2026-11-20T11:00:05Z",
                    "input_tokens": 120,
                    "cache_read_tokens": 0,
                    "output_tokens": 6,
                    "content": "Title checkpoint",
                },
                {
                    "type": "CHECKPOINT",
                    "step_index": 50,
                    "created_at": "2026-11-20T11:05:00Z",
                    "input_tokens": 20000,
                    "cache_read_tokens": 490000,
                    "output_tokens": 4000,
                },
                {
                    "type": "CHECKPOINT",
                    "step_index": 90,
                    "created_at": "2026-11-20T11:10:00Z",
                    "content": "# Resuming from a compaction\nContext summary...",
                },
            ]
            tr_only.write_text("\n".join(json.dumps(x) for x in tr_only_lines) + "\n", encoding="utf-8")
            conv_obj, fb_recs = collect.collect_transcript(tr_only, "tr-only", None)
            self.assertIsNotNone(conv_obj)
            assert conv_obj is not None
            self.assertEqual(conv_obj["ctx_limit"], 0)
            self.assertEqual(conv_obj["compactions"], 2)
            # Non-compaction title checkpoint (< 1000 tokens, no summary marker) must NOT emit KIND_COMPACTION!
            self.assertEqual(len(fb_recs), 2)
            self.assertEqual(fb_recs[0].kind, collect.KIND_REGULAR)
            self.assertEqual(fb_recs[1].kind, collect.KIND_COMPACTION)

    def test_browser_subagent_step85_collected_with_kind2_and_enum1018(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "conv-browser.db"
            # Step 85 across statuses 2, 3, 6 with u[1]=1018 and parent field 11=1318 (must NOT override 1018!)
            m_b1 = _enc_checkpoint_meta(ts=1795000100, model_enum=1018, inp=150000, cache_read=600000, out=12000) + _enc_field_varint(11, 1318)
            m_b2 = _enc_checkpoint_meta(ts=1795000200, model_enum=1018, inp=40000, cache_read=170000, out=3000) + _enc_field_varint(11, 1318)
            m_b3 = _enc_checkpoint_meta(ts=1795000300, model_enum=1018, inp=80000, cache_read=300000, out=5000) + _enc_field_varint(11, 1318)
            _create_conv_db(
                db_path,
                steps=[
                    (81, 85, 2, m_b1),
                    (101, 85, 3, m_b2),
                    (188, 85, 6, m_b3),
                ],
                gen_blobs=[
                    _build_gen_blob(
                        model_enum=1318,
                        mid="gemini-3.8-flash",
                        lbl="Gemini 3.8 Flash (High)",
                        emb_ts=1795000050,
                        ctx_limit=256_000,
                        step_indices=[10],
                    )
                ],
            )
            db_ok, recs, _u, _fu, _sm, _de, _used, ctx_lim, comp = collect.collect_native_db_raw(
                db_path, "conv-browser", None
            )
            self.assertTrue(db_ok)
            self.assertEqual(ctx_lim, 256_000)
            self.assertEqual(comp, 0)
            self.assertEqual(len(recs), 4)
            browser_recs = [r for r in recs if r.kind == collect.KIND_BROWSER_SUBAGENT]
            self.assertEqual(len(browser_recs), 3)
            self.assertTrue(all(r.model == "Gemini Browser Subagent" and r.dur_s == 0 for r in browser_recs))
            self.assertEqual(
                sum(r.inp + r.cache_read + r.out for r in browser_recs),
                (150000 + 600000 + 12000) + (40000 + 170000 + 3000) + (80000 + 300000 + 5000),
            )

    def test_transcript_rewind_decreasing_step_and_user_input_not_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tr = Path(tmp) / "transcript.jsonl"
            lines = [
                # Segment 1: step 0 USER_INPUT, step 1 PLANNER, step 5 USER_INPUT, step 6 PLANNER
                {"type": "USER_INPUT", "step_index": 0, "content": "第一问", "created_at": "2026-11-20T10:00:00Z"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "created_at": "2026-11-20T10:00:01Z",
                    "model": "gemini-3.8-flash-high",
                    "input_tokens": 1000,
                    "cache_read_tokens": 0,
                    "output_tokens": 50,
                },
                {"type": "USER_INPUT", "step_index": 5, "content": "第二问", "created_at": "2026-11-20T10:01:00Z"},
                # Rewind 1: billed PLANNER_RESPONSE lands directly on step_index=5 (occupied by USER_INPUT!) -> MUST NOT overwrite USER_INPUT!
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 5,
                    "created_at": "2026-11-20T10:02:00Z",
                    "model": "gemini-3.8-flash-high",
                    "input_tokens": 2000,
                    "cache_read_tokens": 0,
                    "output_tokens": 80,
                },
                # Rewind 2: step_index decreases to unoccupied index 3 (< 5) -> MUST open new segment so step 4 tool does not leak across branches!
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 3,
                    "created_at": "2026-11-20T10:03:00Z",
                    "model": "gemini-4-neon-xhigh",
                    "input_tokens": 3000,
                    "cache_read_tokens": 0,
                    "output_tokens": 100,
                    "tool_calls": [{"name": "read"}],
                },
                {"type": "GENERIC", "step_index": 4, "created_at": "2026-11-20T10:03:04Z"},
            ]
            tr.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
            recs, user_msgs, _ = collect.collect_transcript_raw(tr)
            self.assertEqual(user_msgs, 2)
            self.assertEqual(len(recs), 3)
            self.assertEqual(recs[0].inp, 1000)
            self.assertEqual(recs[1].inp, 2000)
            self.assertEqual(recs[2].inp, 3000)
            self.assertEqual(recs[2].dur_s, 4)

    def test_human_quote_conv_not_workspace_polluted_or_merged_into_parent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            root.mkdir(parents=True)

            # Main parent conv in demo-workspace
            _create_conv_db(
                root / "conversations" / "conv-main.db",
                steps=[(0, 14, 3, None)],
                gen_blobs=[_build_gen_blob(emb_ts=1795000010, ctx_limit=512_000)],
            )
            # Human @[Quote] conv: parent=conv-main, agent="", user_msgs=2, NO workspace in summaries!
            _create_conv_db(
                root / "conversations" / "conv-quote.db",
                steps=[(0, 14, 3, None), (2, 14, 3, None)],
                gen_blobs=[_build_gen_blob(emb_ts=1795000020, ctx_limit=512_000)],
            )
            # True subagent under conv-main: agent="worker", user_msgs=0, NO workspace -> MUST inherit demo-workspace!
            _create_conv_db(
                root / "conversations" / "conv-sub.db",
                steps=[],
                gen_blobs=[_build_gen_blob(emb_ts=1795000030, ctx_limit=512_000)],
            )
            # True subagent spawned under human quote conv -> root MUST stop at conv-quote (NOT climb to conv-main!)
            _create_conv_db(
                root / "conversations" / "conv-quote-sub.db",
                steps=[],
                gen_blobs=[_build_gen_blob(emb_ts=1795000040, ctx_limit=512_000)],
            )

            _create_summaries_db(
                root / "conversation_summaries.db",
                rows=[
                    ("conv-main", "代码审计主会话", "", "2026-11-20T10:00:00Z", '["file:///D:/demo-workspace"]', "", ""),
                    ("conv-quote", "是不是晚上洗头更容易造成脱发", "", "2026-11-20T10:01:00Z", "", "", ""),
                    ("conv-sub", "完成子任务", "", "2026-11-20T10:02:00Z", "", "worker", "conv-main"),
                    ("conv-quote-sub", "搜索资料", "", "2026-11-20T10:03:00Z", "", "researcher", "conv-quote"),
                ],
                parents=[("conv-quote", "conv-main")],
            )

            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=False)

            data = json.loads((out / "data.json").read_text(encoding="utf-8"))
            by_id = {c["id"]: c for c in data["conversations"]}
            # Human quote conv: workspace NOT polluted to demo-workspace, parent cleared!
            self.assertEqual(by_id["conv-quote"]["workspace"], collect.NO_WORKSPACE_LABEL)
            self.assertEqual(by_id["conv-quote"]["parent"], "")
            # True subagent: workspace inherited & parent preserved!
            self.assertEqual(by_id["conv-sub"]["workspace"], "demo-workspace")
            self.assertEqual(by_id["conv-sub"]["parent"], "conv-main")
            self.assertEqual(by_id["conv-sub"]["title"], "代码审计主会话 · worker")
            # Subagent of human quote conv stops at conv-quote (does NOT climb to conv-main)!
            self.assertEqual(by_id["conv-quote-sub"]["parent"], "conv-quote")
            self.assertEqual(by_id["conv-quote-sub"]["workspace"], collect.NO_WORKSPACE_LABEL)
            self.assertEqual(by_id["conv-quote-sub"]["title"], "是不是晚上洗头更容易造成脱发 · researcher")

    def test_same_second_records_preserve_step_execution_order_and_8tuple_kind(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            root.mkdir(parents=True)

            # Same timestamp 1795000500:
            # step 10 (regular, small tokens -> higher modelIdx=1) runs BEFORE step 11 (compaction, huge tokens -> lower modelIdx=0)
            _create_conv_db(
                root / "conversations" / "conv-order.db",
                steps=[
                    (11, 23, 3, _enc_checkpoint_meta(ts=1795000500, model_enum=1535, inp=500000, out=5000)),
                ],
                step_payloads={11: b"<summary>compact</summary>"},
                gen_blobs=[
                    _build_gen_blob(
                        model_enum=1318,
                        mid="gemini-3.8-flash",
                        lbl="Gemini 3.8 Flash (High)",
                        inp=1000,
                        cache_read=500,
                        out=200,
                        emb_ts=1795000500,
                        step_indices=[10],
                    )
                ],
            )
            _create_summaries_db(
                root / "conversation_summaries.db",
                rows=[("conv-order", "同秒顺序测试", "", "2026-11-20T10:00:00Z", "", "", "")],
                parents=[],
            )
            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=False)

            data = json.loads((out / "data.json").read_text(encoding="utf-8"))
            models = data["models"]
            recs = data["records"]
            self.assertEqual(len(recs), 2)
            # Model 0 is Gemini 4 Neon (higher tokens), Model 1 is Gemini 3.8 Flash
            self.assertEqual(models[0], "Gemini 4 Neon (XHigh)")
            self.assertEqual(models[1], "Gemini 3.8 Flash (High)")
            # Despite modelIdx 1 > modelIdx 0, step 10 (regular) MUST stay BEFORE step 11 (compaction)!
            self.assertEqual(len(recs[0]), 8)
            self.assertEqual(len(recs[1]), 8)
            self.assertEqual(recs[0][collect.REC_MODEL], 1)
            self.assertEqual(recs[0][collect.REC_KIND], collect.KIND_REGULAR)
            self.assertEqual(recs[1][collect.REC_MODEL], 0)
            self.assertEqual(recs[1][collect.REC_KIND], collect.KIND_COMPACTION)


class EndToEndTitlesCacheAndDiscoveryTests(unittest.TestCase):
    def _build_fixture_tree(self, base: Path) -> tuple[Path, Path]:
        root = base / "antigravity"
        cli = base / "antigravity-cli"
        out = base / "out"
        root.mkdir(parents=True)
        cli.mkdir(parents=True)

        # 1. Preview recovery (empty title, clean preview) + ctx_limit & real DB-only compaction
        _create_conv_db(
            root / "conversations" / "conv-preview.db",
            steps=[
                (5, 23, 3, _enc_checkpoint_meta(ts=1795000005, model_enum=1050, inp=110, out=6)),
                (80, 23, 3, _enc_checkpoint_meta(ts=1795000080, model_enum=1320, inp=250000, out=3000)),
            ],
            step_payloads={
                5: b"title checkpoint",
                80: b"<summary>real compaction</summary>",
            },
            gen_blobs=[
                _build_gen_blob(
                    model_enum=1320,
                    mid="gemini-3.8-flash",
                    lbl="Gemini 3.8 Flash (Low)",
                    ctx_limit=256_000,
                )
            ],
        )

        # 2. Merge-order protection: primary has raw prompt in preview, sibling CLI has clean title
        _create_conv_db(
            cli / "conversations" / "conv-cli-merge.db",
            gen_blobs=[
                _build_gen_blob(
                    model_enum=1527,
                    mid="gemini-4-hydrogen",
                    lbl="Gemini 4 Hydrogen (Low)",
                    ctx_limit=512_000,
                )
            ],
        )

        # 3. Swarm main conv with low-quality DB title + grandchild subagent chain + 0-record intermediate
        swarm_dir = root / "brain" / "conv-swarm-root" / ".system_generated" / "swarm"
        swarm_dir.mkdir(parents=True)
        (swarm_dir / "members.json").write_text(
            json.dumps({"title": "物理仿真实验平台", "members": []}, ensure_ascii=False),
            encoding="utf-8",
        )
        # conv-swarm-root has NO direct token DB (0-record ancestor -> must be synthesized!)
        _create_conv_db(
            root / "conversations" / "conv-worker.db",
            gen_blobs=[_build_gen_blob(model_enum=1669, mid="gemini-flash-worker-agy", lbl="Wrong Parent Label", emb_ts=1795000100)],
        )

        # 4. Cross-dir duplicate conv_id: primary has empty skeleton DB, CLI has real larger DB
        _create_conv_db(root / "conversations" / "conv-dup.db", gen_blobs=[])
        _create_conv_db(
            cli / "conversations" / "conv-dup.db",
            gen_blobs=[_build_gen_blob(model_enum=1438, mid="gemini-4-carbon", lbl="Gemini 4 Carbon (Low)", emb_ts=1795000200)],
        )

        # 5. Filename containing '-wal' inside stem (must NOT be skipped!)
        _create_conv_db(
            root / "conversations" / "my-wallet.db",
            gen_blobs=[_build_gen_blob(model_enum=342, mid="gpt-oss-120b-medium", lbl="GPT-OSS 120B (Medium)", emb_ts=1795000300)],
        )

        # Summaries DBs
        _create_summaries_db(
            root / "conversation_summaries.db",
            rows=[
                ("conv-preview", "", "静态资源服务部署方案", "2026-11-20T10:00:00Z", '["file:///D:/demo-workspace"]', "", ""),
                ("conv-cli-merge", "", "<USER_REQUEST> 很长很长的原始用户提示词不应覆盖兄弟库语义标题", "2026-11-20T10:00:00Z", "", "", ""),
                ("conv-swarm-root", "/swarm 请帮我写一个仿真示例", "/swarm 请帮我写一个仿真示例", "2026-11-20T10:00:00Z", '["file:///D:/demo-workspace"]', "", ""),
                ("conv-worker", "已实现 src/sim.js", "", "2026-11-20T10:01:00Z", "", "ui-renderer", "conv-swarm-root"),
                ("conv-dup", "跨目录重复会话", "", "2026-11-20T10:02:00Z", '["file:///D:/demo-workspace"]', "", ""),
                ("my-wallet", "钱包测试 </script>\u2028行分隔", "", "2026-11-20T10:03:00Z", '["file:///D:/demo-workspace"]', "", ""),
            ],
            parents=[],
        )
        _create_summaries_db(
            cli / "conversation_summaries.db",
            rows=[
                ("conv-cli-merge", "Clean Semantic CLI Title", "", "2026-11-20T10:00:00Z", '["file:///D:/demo-workspace"]', "", ""),
            ],
            parents=[],
        )
        return root, out

    def test_titles_models_js_escape_and_incremental_cache_equivalence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root, out = self._build_fixture_tree(base)

            # Treat fixture `root` as default root by patching expanduser
            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                stats_full = collect.run_collect(root=root, out=out, verbose=False, use_cache=False)
                self.assertFalse(stats_full["unchanged"])
                full_json = json.loads((out / "data.json").read_text(encoding="utf-8"))
                js_text = (out / "data.js").read_text(encoding="utf-8")
                json_mtime_before = (out / "data.json").stat().st_mtime_ns
                js_mtime_before = (out / "data.js").stat().st_mtime_ns

                # Check JS safety escaping
                self.assertNotIn("</script>", js_text)
                self.assertIn("<\\/script>", js_text)
                self.assertNotIn("\u2028", js_text)

                # Verify titles, ctx_limit, compactions, & synthesized 0-record root ancestor
                by_id = {c["id"]: c for c in full_json["conversations"]}
                self.assertEqual(by_id["conv-preview"]["title"], "静态资源服务部署方案")
                self.assertEqual(by_id["conv-preview"]["ctx_limit"], 256_000)
                self.assertEqual(by_id["conv-preview"]["compactions"], 1)
                self.assertEqual(by_id["conv-cli-merge"]["title"], "Clean Semantic CLI Title")
                self.assertEqual(by_id["conv-cli-merge"]["ctx_limit"], 512_000)
                self.assertEqual(by_id["conv-cli-merge"]["compactions"], 0)
                self.assertEqual(by_id["conv-swarm-root"]["title"], "物理仿真实验平台")
                self.assertEqual(by_id["conv-swarm-root"]["ctx_limit"], 0)
                self.assertEqual(by_id["conv-swarm-root"]["compactions"], 0)
                self.assertEqual(by_id["conv-worker"]["title"], "物理仿真实验平台 · ui-renderer")
                self.assertEqual(by_id["conv-worker"]["workspace"], "demo-workspace")
                self.assertIn("conv-dup", by_id)
                self.assertIn("my-wallet", by_id)

                # Verify the current cache schema is written and round-trips identically.
                cache_doc = json.loads((out / collect.CACHE_FILENAME).read_text(encoding="utf-8"))
                self.assertEqual(cache_doc["schema_version"], collect.CACHE_SCHEMA_VERSION)
                self.assertEqual(cache_doc["entries"]["conv-preview"]["ctx_limit"], 256_000)
                self.assertEqual(cache_doc["entries"]["conv-preview"]["compactions"], 1)
                self.assertNotIn("step_models", cache_doc["entries"]["conv-preview"])
                self.assertIn("models", cache_doc["entries"]["conv-preview"])

                # Verify all models accurately resolved & 8-tuple records emitted
                self.assertTrue(all(len(r) == 8 for r in full_json["records"]))
                self.assertEqual(
                    set(full_json["models"]),
                    {
                        "Gemini 3.8 Flash (Low)",
                        "Gemini 4 Hydrogen (Low)",
                        "Gemini Flash Worker",
                        "Gemini 4 Carbon (Low)",
                        "GPT-OSS 120B (Medium)",
                    },
                )
                self.assertEqual(stats_full["cache_hits"], 0)
                self.assertGreater(stats_full["cache_misses"], 0)

                # Run incremental sync with zero changes -> unchanged=True fast-path & 0 disk writes!
                stats_inc = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertTrue(stats_inc["unchanged"])
                self.assertEqual((out / "data.json").stat().st_mtime_ns, json_mtime_before)
                self.assertEqual((out / "data.js").stat().st_mtime_ns, js_mtime_before)
                inc_json = json.loads((out / "data.json").read_text(encoding="utf-8"))
                self.assertEqual(stats_inc["cache_misses"], 0)
                self.assertEqual(stats_inc["cache_hits"], stats_full["cache_misses"])
                self.assertEqual(inc_json["models"], full_json["models"])
                self.assertEqual(inc_json["conversations"], full_json["conversations"])
                self.assertEqual(inc_json["records"], full_json["records"])

                # Update Swarm title WITHOUT changing DB -> invalidates unchanged fast-path & reflects new title!
                swarm_file = root / "brain" / "conv-swarm-root" / ".system_generated" / "swarm" / "members.json"
                swarm_file.write_text(
                    json.dumps({"title": "新版布料实验室", "members": []}, ensure_ascii=False),
                    encoding="utf-8",
                )
                stats_title = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertFalse(stats_title["unchanged"])
                title_json = json.loads((out / "data.json").read_text(encoding="utf-8"))
                self.assertEqual(stats_title["cache_misses"], 0)
                by_id_updated = {c["id"]: c for c in title_json["conversations"]}
                self.assertEqual(by_id_updated["conv-worker"]["title"], "新版布料实验室 · ui-renderer")

                # Modify one DB -> unchanged=False & only that 1 conversation misses cache!
                _create_conv_db(
                    root / "conversations" / "my-wallet.db",
                    gen_blobs=[
                        _build_gen_blob(model_enum=342, mid="gpt-oss-120b-medium", lbl="GPT-OSS 120B (Medium)", emb_ts=1795000300, inp=2000),
                        _build_gen_blob(model_enum=1534, mid="gemini-4-neon", lbl="Gemini 4 Neon (Low)", emb_ts=1795000400, inp=3000),
                    ],
                )
                stats_mod = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertFalse(stats_mod["unchanged"])
                self.assertEqual(stats_mod["cache_misses"], 1)
                mod_json = json.loads((out / "data.json").read_text(encoding="utf-8"))
                self.assertIn("Gemini 4 Neon (Low)", mod_json["models"])

                # Delete one DB -> unchanged=False & pruned from output and cache
                (root / "conversations" / "my-wallet.db").unlink()
                stats_del = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertFalse(stats_del["unchanged"])
                self.assertEqual(stats_del["cache_misses"], 0)
                del_json = json.loads((out / "data.json").read_text(encoding="utf-8"))
                self.assertNotIn("my-wallet", {c["id"] for c in del_json["conversations"]})

                # Touching a 0-byte -wal file must NOT invalidate cache; non-empty -wal MUST invalidate
                wal_file = root / "conversations" / "conv-preview.db-wal"
                wal_file.write_bytes(b"")
                stats_zero_wal = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertEqual(stats_zero_wal["cache_misses"], 0)
                self.assertTrue(stats_zero_wal["unchanged"])
                wal_file.write_bytes(b"nonempty-wal-change")
                stats_nonempty_wal = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertEqual(stats_nonempty_wal["cache_misses"], 1)
                self.assertFalse(stats_nonempty_wal["unchanged"])

    def test_failed_db_is_never_cached(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            _create_conv_db(
                root / "conversations" / "conv-lock.db",
                gen_blobs=[_build_gen_blob(emb_ts=1795000500)],
            )

            # Simulate locked/failed DB read on first run
            with mock.patch(
                "collector.sources.collect_native_db_raw",
                return_value=(False, [], 0, None, {}, 0, False, 0, 0),
            ):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)

            cache_data = json.loads((out / collect.CACHE_FILENAME).read_text(encoding="utf-8"))
            self.assertNotIn("conv-lock", cache_data["entries"])

            # Next run succeeds and recovers the conversation
            stats = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
            self.assertEqual(stats["conversations"], 1)
            self.assertEqual(stats["cache_misses"], 1)


class CollectionSnapshotTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.root = base / "source"
        self.out = base / "out"
        self.conv = self.root / "conversations" / "c1.db"
        self.ts = 1795000000
        _create_conv_db(self.conv, gen_blobs=[_build_gen_blob(emb_ts=self.ts)])

    def collect(self, *, use_cache: bool = True) -> dict:
        return collect.run_collect(self.root, self.out, verbose=False, use_cache=use_cache)

    def update_conversation(self, ts: int | None) -> None:
        with closing(sqlite3.connect(self.conv)) as conn, conn:
            conn.execute("UPDATE gen_metadata SET data=?", (_build_gen_blob(emb_ts=ts),))

    def snapshot(self) -> dict[str, bytes]:
        names = ("data.json", "data.js", collect.DB_FILENAME, collect.CACHE_FILENAME)
        return {name: (self.out / name).read_bytes() for name in names}

    def json_timestamp(self) -> int:
        return json.loads((self.out / "data.json").read_text(encoding="utf-8"))["records"][0][0]

    def test_source_scan_errors_leave_complete_snapshot(self) -> None:
        self.collect()
        previous = self.snapshot()
        real_scandir = os.scandir
        for error_type in (PermissionError, NotADirectoryError):
            for dirname in ("conversations", "brain"):
                def scan(path):
                    if path == self.root / dirname:
                        raise error_type(os.fspath(path))
                    return real_scandir(path)

                with self.subTest(dirname=dirname, error=error_type.__name__):
                    with mock.patch("collector.discovery.os.scandir", side_effect=scan):
                        with self.assertRaises(error_type):
                            self.collect()
                    self.assertEqual(self.snapshot(), previous)
        with self.assertRaises(NotADirectoryError):
            collect.run_collect(self.conv, self.out, verbose=False)
        self.assertEqual(self.snapshot(), previous)
        self.assertTrue(self.collect()["unchanged"])

    def test_sqlite_build_and_mid_publish_errors_leave_complete_snapshot(self) -> None:
        self.collect()
        previous = self.snapshot()
        self.update_conversation(self.ts + 3600)

        with mock.patch("collector.pipeline.build_dashboard_sqlite", side_effect=OSError("build failed")):
            with self.assertRaisesRegex(OSError, "build failed"):
                self.collect()
        self.assertEqual(self.snapshot(), previous)

        def replace(src, dst):
            if dst == self.out / "data.js" and src.parent.name == "incoming":
                raise OSError("publish failed")
            collect._replace_with_retry(src, dst)

        with mock.patch("collector.outputs._replace_with_retry", side_effect=replace):
            with self.assertRaisesRegex(OSError, "publish failed"):
                self.collect()
        self.assertEqual(self.snapshot(), previous)
        self.assertEqual(list(self.out.glob(".collect-*")), [])

        result = self.collect()
        self.assertEqual(self.json_timestamp(), self.ts + 3600)
        self.assertEqual(
            collect.read_dashboard_meta_quick(self.out / collect.DB_FILENAME)["data_version"],
            result["data_version"],
        )

    def test_next_sync_recovers_interrupted_publication_before_scanning(self) -> None:
        self.collect()
        previous = self.snapshot()
        self.update_conversation(self.ts + 3600)

        def replace(src, dst):
            if dst == self.out / "data.js" and src.parent.name == "incoming":
                raise KeyboardInterrupt()
            collect._replace_with_retry(src, dst)

        with (
            mock.patch("collector.outputs._replace_with_retry", side_effect=replace),
            mock.patch("collector.outputs._rollback_snapshot", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.collect()
        self.assertNotEqual(self.snapshot()["data.json"], previous["data.json"])

        with mock.patch("collector.pipeline.discover_conversation_db_candidates", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.collect()
        self.assertEqual(self.snapshot(), previous)
        self.assertEqual(list(self.out.glob(".collect-*")), [])

    def test_concurrent_collects_read_sources_in_publication_order(self) -> None:
        first_ready = Event()
        release_first = Event()
        second_started = Event()
        real_build_payload = collect.build_payload
        build_count = 0

        def build(*args, **kwargs):
            nonlocal build_count
            build_count += 1
            first = build_count == 1
            result = real_build_payload(*args, **kwargs)
            if first:
                first_ready.set()
                if not release_first.wait(4):
                    raise TimeoutError("test did not release first collector")
            return result

        def second_collect():
            second_started.set()
            return self.collect(use_cache=False)

        with mock.patch("collector.pipeline.build_payload", side_effect=build):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(self.collect, use_cache=False)
                try:
                    self.assertTrue(first_ready.wait(3))
                    self.update_conversation(self.ts + 3600)
                    second = pool.submit(second_collect)
                    self.assertTrue(second_started.wait(3))
                    with self.assertRaises(FutureTimeoutError):
                        second.result(timeout=0.15)
                    self.assertEqual(build_count, 1)
                finally:
                    release_first.set()
                first.result(timeout=3)
                newest = second.result(timeout=3)

        self.assertEqual(self.json_timestamp(), self.ts + 3600)
        self.assertEqual(
            collect.read_dashboard_meta_quick(self.out / collect.DB_FILENAME)["data_version"],
            newest["data_version"],
        )

    def test_metadata_timestamp_change_invalidates_only_affected_native_cache(self) -> None:
        self.update_conversation(None)
        os.utime(self.conv, (self.ts, self.ts))
        _create_conv_db(
            self.root / "conversations" / "c2.db",
            gen_blobs=[_build_gen_blob(emb_ts=self.ts + 7200)],
        )
        self.collect()
        self.assertEqual(self.json_timestamp(), self.ts)

        new_ts = self.ts + 3600
        summary_ts = datetime.fromtimestamp(new_ts, tz=timezone.utc).isoformat()
        c2_summary_ts = datetime.fromtimestamp(self.ts + 9000, tz=timezone.utc).isoformat()
        # Even when c2's summary timestamp changes, c2 has embedded emb_ts (used_meta_ts=False) -> stays cached!
        _create_summaries_db(
            self.root / "conversation_summaries.db",
            rows=[
                ("c1", "Title", "", summary_ts, "", "", ""),
                ("c2", "Title 2", "", c2_summary_ts, "", "", ""),
            ],
        )
        changed = self.collect()
        self.assertEqual((changed["cache_hits"], changed["cache_misses"]), (1, 1))
        self.assertEqual(self.json_timestamp(), new_ts)
        self.assertTrue(self.collect()["unchanged"])
        self.collect(use_cache=False)
        self.assertEqual(self.json_timestamp(), new_ts)

    def test_new_summary_recovers_records_from_an_empty_cached_conversation(self) -> None:
        self.update_conversation(None)
        os.utime(self.conv, (1, 1))
        self.collect()
        payload_path = self.out / "data.json"
        self.assertEqual(json.loads(payload_path.read_text(encoding="utf-8"))["records"], [])
        self.assertTrue(self.collect()["unchanged"])

        new_ts = self.ts + 3600
        summary_ts = datetime.fromtimestamp(new_ts, tz=timezone.utc).isoformat()
        _create_summaries_db(
            self.root / "conversation_summaries.db",
            rows=[("c1", "Title", "", summary_ts, "", "", "")],
        )
        updated = self.collect()
        self.assertEqual((updated["cache_hits"], updated["cache_misses"]), (0, 1))
        self.assertEqual(self.json_timestamp(), new_ts)
        self.assertTrue(self.collect()["unchanged"])

    def test_scratch_cleanup_lock_does_not_fail_committed_sync_and_reaps_orphans(self) -> None:
        self.collect()
        self.update_conversation(self.ts + 3600)

        # Simulate Windows PermissionError when rmtree removes the retired scratch dir AFTER publish succeeded.
        with (
            mock.patch("collector.outputs.shutil.rmtree", side_effect=PermissionError("WinError 32")),
            mock.patch("collector.outputs.time.sleep"),
        ):
            res = self.collect()
        self.assertEqual(self.json_timestamp(), self.ts + 3600)
        self.assertEqual(
            collect.read_dashboard_meta_quick(self.out / collect.DB_FILENAME)["data_version"],
            res["data_version"],
        )
        leftovers = [p for p in self.out.glob(".collect-*") if p.name != ".collect-publish"]
        self.assertEqual(len(leftovers), 1)

        # Next sync reaps the orphaned scratch dir cleanly and still hits unchanged fast-path!
        res2 = self.collect()
        self.assertTrue(res2["unchanged"])
        self.assertEqual(list(self.out.glob(".collect-*")), [])

    def test_discovery_tolerates_transient_wal_lock_and_missing_brain_dirs(self) -> None:
        from collector.cache import LoadedCacheDoc

        # LoadedCacheDoc must not expose a shared mutable default dict for swarm_cache
        self.assertIsNone(LoadedCacheDoc({}, None, None, None).swarm_cache)

        wal = Path(f"{self.conv}-wal")
        wal.write_bytes(b"transient-wal")
        real_stat = os.stat

        def flaky_stat(path, *args, **kwargs):
            if os.fspath(path) == os.fspath(wal):
                raise PermissionError(5, "Access is denied", os.fspath(path))
            return real_stat(path, *args, **kwargs)

        with (
            mock.patch("collector.discovery.os.stat", side_effect=flaky_stat),
            mock.patch("collector.discovery.time.sleep"),
        ):
            cands = collect.discover_conversation_db_candidates(self.root, is_default_root=False)
        self.assertIn("c1", cands)

        # The optional brain directory need not exist.
        artifacts = collect.discover_brain_artifacts(self.root, is_default_root=False)
        self.assertEqual(artifacts.transcript_map, {})

        # Vanishing brain entry during is_dir() -> skipped safely without crashing scan
        (self.root / "brain" / "vanishing").mkdir(parents=True)

        class _VanishingEntry:
            name = "vanishing"
            path = str(self.root / "brain" / "vanishing")

            def is_dir(self, *, follow_symlinks: bool = True) -> bool:
                raise FileNotFoundError(self.path)

        class _FakeScandir:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def __iter__(self):
                return iter([_VanishingEntry()])

        with mock.patch("collector.discovery.os.scandir", return_value=_FakeScandir()):
            artifacts2 = collect.discover_brain_artifacts(self.root, is_default_root=False)
        self.assertEqual(artifacts2.transcript_map, {})


class AuditRegressionTests(unittest.TestCase):
    """Regression suite covering all P0/P1/P2 audit fixes across collector modules."""

    def test_proto_strict_truncation_overlong_and_submessage_merge(self) -> None:
        # Truncated varint must NOT emit bogus 0
        self.assertEqual(collect.parse_fields(b"\x08"), {})
        # Truncated wt=2 length must NOT overwrite previously parsed wt=2 field
        self.assertEqual(collect.parse_fields(b"\x12\x03abc\x12"), {2: b"abc"})
        # Overlong 11-byte varint (shift >= 70) must be rejected cleanly
        overlong = b"\x08" + (b"\x80" * 10) + b"\x01"
        self.assertEqual(collect.parse_fields(overlong), {})
        # Repeated embedded wt=2 submessage merges when in merge_fields, while strings stay last-wins
        sub1 = _enc_field_varint(2, 111)
        sub2 = _enc_field_varint(3, 222)
        buf = (
            _enc_field_bytes(4, sub1)
            + _enc_field_bytes(4, sub2)
            + _enc_field_bytes(19, b"first-mid")
            + _enc_field_bytes(19, b"second-mid")
        )
        parsed = collect.parse_fields(buf, merge_fields=frozenset((4,)))
        self.assertEqual(parsed[19], b"second-mid")
        merged_sub = collect.parse_fields(parsed[4])  # type: ignore[arg-type]
        self.assertEqual(merged_sub[2], 111)
        self.assertEqual(merged_sub[3], 222)

    def test_proto_negative_one_tokens_and_enum_never_pollute_or_overflow_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            # Raw -1 encoded as 10-byte unsigned varint 18446744073709551615 in inp/out/cache/model_enum
            bad_gen = _build_gen_blob(
                model_enum=-1,
                mid="gemini-3.8-flash-high",
                lbl="Gemini 3.8 Flash (High)",
                inp=-1,
                cache_read=500,
                out=-1,
                emb_ts=1795000010,
            )
            bad_browser = _enc_checkpoint_meta(
                ts=1795000020, model_enum=-1, inp=-1, cache_read=100, out=-1
            )
            _create_conv_db(
                root / "conversations" / "conv-neg1.db",
                steps=[(10, 85, 3, bad_browser)],
                gen_blobs=[bad_gen],
            )
            _create_summaries_db(
                root / "conversation_summaries.db",
                rows=[("conv-neg1", "负一测试", "", "2026-11-20T10:00:00Z", "", "", "")],
                parents=[],
            )
            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                stats = collect.run_collect(root=root, out=out, verbose=False, use_cache=False)
            self.assertEqual(stats["records"], 2)
            data = json.loads((out / "data.json").read_text(encoding="utf-8"))
            for r in data["records"]:
                self.assertEqual(r[collect.REC_INP], 0)
                self.assertEqual(r[collect.REC_OUT], 0)
                self.assertLess(r[collect.REC_CACHE], 10_000)
            # SQLite built cleanly without OverflowError
            self.assertTrue((out / collect.DB_FILENAME).is_file())

    def test_db_candidate_sort_key_and_transcript_map_prefer_newest_mtime(self) -> None:
        # Newer checkpointed DB (569KB, wal=0) MUST beat 65-day-old huge-WAL copy (536KB + 4256KB)
        old_wal = (1, Path("ide/a.db"), 1_000_000_000, 536_000, 1_000_000_000, 4_256_000)
        new_chk = (0, Path("agy/a.db"), 2_000_000_000, 569_000, 0, 0)
        ordered = sorted([old_wal, new_chk], key=collect._db_candidate_sort_key)
        self.assertEqual(ordered[0][1], Path("agy/a.db"))

        # Multi-root transcript_map picks newest mtime instead of first-directory-wins
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            r1 = base / "antigravity"
            r2 = base / "antigravity-cli"
            tr1 = r1 / "brain" / "c1" / ".system_generated" / "logs" / "transcript.jsonl"
            tr2 = r2 / "brain" / "c1" / ".system_generated" / "logs" / "transcript.jsonl"
            tr1.parent.mkdir(parents=True)
            tr2.parent.mkdir(parents=True)
            tr1.write_text("{}\n", encoding="utf-8")
            tr2.write_text("{}\n", encoding="utf-8")
            os.utime(tr1, (1795000000, 1795000000))
            os.utime(tr2, (1795090000, 1795090000))
            artifacts = collect.discover_brain_artifacts(r1, is_default_root=True)
            self.assertEqual(artifacts.transcript_map["c1"], tr2)

    def test_summaries_db_failure_disables_fast_path_and_immutable_fallback_works(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            _create_conv_db(
                root / "conversations" / "conv-meta-fail.db",
                gen_blobs=[_build_gen_blob(emb_ts=1795000100)],
            )
            sum_db = root / "conversation_summaries.db"
            _create_summaries_db(
                sum_db,
                rows=[("conv-meta-fail", "真实标题", "", "2026-11-20T10:00:00Z", '["file:///D:/proj"]', "", "")],
            )
            # Simulate locked/failed summaries DB read on run 1
            with (
                mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)),
                mock.patch(
                    "collector.metadata._read_single_summaries_db_checked",
                    return_value=(False, {}, {}),
                ),
            ):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)

            cache_doc = json.loads((out / collect.CACHE_FILENAME).read_text(encoding="utf-8"))
            self.assertIsNone(cache_doc["outputs_fp"])
            self.assertIsNone(cache_doc["meta_fp"])

            # Run 2 with recovered summaries DB MUST NOT take fast-path and MUST restore real title/workspace
            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                stats2 = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
            self.assertFalse(stats2["unchanged"])
            data2 = json.loads((out / "data.json").read_text(encoding="utf-8"))
            self.assertEqual(data2["conversations"][0]["title"], "真实标题")
            self.assertEqual(data2["conversations"][0]["workspace"], "proj")

            # Verify immutable=1 fallback in unified sqlite_utils
            real_connect = sqlite3.connect
            calls: list[str] = []

            def flaky_connect(database: str, *args: object, **kwargs: object) -> sqlite3.Connection:
                calls.append(database)
                if "immutable=1" not in database:
                    raise sqlite3.OperationalError("attempt to write a readonly database")
                return real_connect(database, *args, **kwargs)

            with mock.patch("collector.sqlite_utils.sqlite3.connect", side_effect=flaky_connect):
                summaries, _ = collect._read_single_summaries_db(sum_db)
            self.assertIn("conv-meta-fail", summaries)
            self.assertTrue(any("immutable=1" in u for u in calls))

    def test_compaction_rewind_within_120s_stepless_dedup_and_out_tokens_threshold(self) -> None:
        # _is_real_transcript_compaction must include output_tokens in total
        self.assertTrue(
            collect._is_real_transcript_compaction(
                {"type": "CHECKPOINT", "input_tokens": 500, "cache_read_tokens": 0, "output_tokens": 600}
            )
        )
        self.assertFalse(
            collect._is_real_transcript_compaction(
                {"type": "CHECKPOINT", "input_tokens": 100, "cache_read_tokens": 0, "output_tokens": 20}
            )
        )

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "conv-rewind-120s.db"
            tr_path = base / "transcript.jsonl"
            # DB holds ONLY latest compaction at step 100 (t=1795000060, inp=510000, out=4500)
            # plus another compaction at step 200 (t=1795000200, inp=600000, out=5000)
            _create_conv_db(
                db_path,
                steps=[
                    (100, 23, 3, _enc_checkpoint_meta(ts=1795000060, model_enum=1535, inp=510000, out=4500)),
                    (200, 23, 3, _enc_checkpoint_meta(ts=1795000200, model_enum=1535, inp=600000, out=5000)),
                ],
                gen_blobs=[_build_gen_blob(emb_ts=1795000000)],
            )
            from datetime import datetime, timezone

            def iso(ts: int) -> str:
                return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")

            tr_lines = [
                # Earlier compaction on step 100 ONLY 60s before DB's latest -> MUST NOT be swallowed!
                {
                    "type": "CHECKPOINT",
                    "step_index": 100,
                    "created_at": iso(1795000000),
                    "input_tokens": 500000,
                    "cache_read_tokens": 0,
                    "output_tokens": 5000,
                },
                # Latest compaction on step 100 matching DB exactly -> deduped (DB model wins)
                {
                    "type": "CHECKPOINT",
                    "step_index": 100,
                    "created_at": iso(1795000060),
                    "input_tokens": 510000,
                    "cache_read_tokens": 0,
                    "output_tokens": 4500,
                },
                # Step-less checkpoint matching DB step 200 -> MUST NOT double-count!
                {
                    "type": "CHECKPOINT",
                    "created_at": iso(1795000202),
                    "input_tokens": 600000,
                    "cache_read_tokens": 0,
                    "output_tokens": 5000,
                },
                # Small non-compaction title checkpoint -> MUST NOT emit KIND_COMPACTION!
                {
                    "type": "CHECKPOINT",
                    "step_index": 5,
                    "created_at": iso(1795000005),
                    "input_tokens": 80,
                    "cache_read_tokens": 0,
                    "output_tokens": 10,
                },
            ]
            tr_path.write_text("\n".join(json.dumps(x) for x in tr_lines) + "\n", encoding="utf-8")
            res = collect.collect_native_db_raw(db_path, "conv-rewind-120s", tr_path)
            self.assertIsInstance(res, collect.NativeDbExtraction)
            comp_recs = [r for r in res.raw_records if r.kind == collect.KIND_COMPACTION]
            # Expect exactly 3 real compactions: earlier step 100 (500k) + DB step 100 (510k) + DB step 200 (600k)
            self.assertEqual(len(comp_recs), 3)
            self.assertEqual(sorted(r.inp for r in comp_recs), [500000, 510000, 600000])
            self.assertEqual(res.compactions, 3)

    def test_transcript_out_of_order_step_index_and_no_step_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tr = Path(tmp) / "transcript.jsonl"
            lines = [
                {"type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "2026-11-20T10:00:00Z", "model": "gemini-3.8-flash-high", "input_tokens": 1000, "cache_read_tokens": 0, "output_tokens": 50, "tool_calls": [{"a": 1}, {"a": 2}]},
                # Out-of-order: step 3 logged before step 2 (step 2 has earlier ts -> same segment!)
                {"type": "GENERIC", "step_index": 3, "created_at": "2026-11-20T10:00:06Z"},
                {"type": "GENERIC", "step_index": 2, "created_at": "2026-11-20T10:00:03Z"},
                # Duplicate retry of step 1 -> must NOT double-count!
                {"type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "2026-11-20T10:00:00Z", "model": "gemini-3.8-flash-high", "input_tokens": 1000, "cache_read_tokens": 0, "output_tokens": 50},
                # Duplicate no_step entries -> must collapse!
                {"type": "PLANNER_RESPONSE", "created_at": "2026-11-20T10:01:00Z", "model": "gemini-3.8-flash-high", "input_tokens": 400, "cache_read_tokens": 0, "output_tokens": 40},
                {"type": "PLANNER_RESPONSE", "created_at": "2026-11-20T10:01:00Z", "model": "gemini-3.8-flash-high", "input_tokens": 400, "cache_read_tokens": 0, "output_tokens": 40},
            ]
            tr.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
            recs, _, _ = collect.collect_transcript_raw(tr)
            self.assertEqual(len(recs), 2)
            self.assertEqual(recs[0].dur_s, 6)
            self.assertEqual(recs[1].inp, 400)

    def test_db_only_special_steps_does_not_block_transcript_regular_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "conv-special.db"
            tr_path = base / "transcript.jsonl"
            # DB has step_type=85 (browser) & step_type=23 (compaction), ZERO gen_metadata!
            _create_conv_db(
                db_path,
                steps=[
                    (10, 85, 3, _enc_checkpoint_meta(ts=1795000100, model_enum=1018, inp=5000, out=500)),
                    (20, 23, 3, _enc_checkpoint_meta(ts=1795000200, model_enum=1535, inp=200000, out=2000)),
                ],
                gen_blobs=[],
            )
            tr_lines = [
                {"type": "USER_INPUT", "step_index": 0, "content": "主对话请求"},
                {"type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "2026-11-20T10:00:00Z", "model": "gemini-4-neon-xhigh", "input_tokens": 8000, "cache_read_tokens": 0, "output_tokens": 400},
                {"type": "CHECKPOINT", "step_index": 20, "created_at": "2026-11-20T10:03:20Z", "input_tokens": 200000, "cache_read_tokens": 0, "output_tokens": 2000},
            ]
            tr_path.write_text("\n".join(json.dumps(x) for x in tr_lines) + "\n", encoding="utf-8")
            ext = collect._extract_single_conversation(
                "conv-special",
                [(db_path, 1, 1, 0, 0)],
                tr_path,
                need_first_user=True,
                fallback_meta_ts=0,
            )
            kinds = [r.kind for r in ext.raw_records]
            # Must contain 1 regular (from transcript) + 1 browser (from DB) + 1 compaction (deduped, NOT 2!)
            self.assertEqual(kinds.count(collect.KIND_REGULAR), 1)
            self.assertEqual(kinds.count(collect.KIND_BROWSER_SUBAGENT), 1)
            self.assertEqual(kinds.count(collect.KIND_COMPACTION), 1)
            self.assertEqual(len(ext.raw_records), 3)

    def test_browser_and_compaction_fallback_ts_use_own_step_idx_and_ordinal_alignment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "conv-ts-align.db"
            # step 10 (ts=1795000100), step 20 browser (NO ts), step 30 compaction (NO ts), step 100 (ts=1795009999)
            step10_meta = _enc_field_bytes(1, _enc_timestamp(1795000100))
            step100_meta = _enc_field_bytes(1, _enc_timestamp(1795009999))
            browser_no_ts = _enc_field_bytes(
                9, _enc_field_varint(1, 1999) + _enc_field_varint(2, 5000) + _enc_field_varint(3, 100)
            )
            comp_no_ts = _enc_field_bytes(
                9, _enc_field_varint(1, 1535) + _enc_field_varint(2, 50000) + _enc_field_varint(3, 500)
            )
            _create_conv_db(
                db_path,
                steps=[
                    (10, 15, 3, step10_meta),
                    (20, 85, 3, browser_no_ts),
                    (30, 23, 3, comp_no_ts),
                    (100, 15, 3, step100_meta),
                ],
                gen_blobs=[
                    _build_gen_blob(emb_ts=None, step_indices=[10]),
                    _build_gen_blob(emb_ts=None, step_indices=[100]),
                ],
            )
            res = collect.collect_native_db_raw(db_path, "conv-ts-align", None)
            browser_rec = [r for r in res.raw_records if r.kind == collect.KIND_BROWSER_SUBAGENT][0]
            comp_rec = [r for r in res.raw_records if r.kind == collect.KIND_COMPACTION][0]
            # Step 20 & 30 are much closer to step 10 (1795000100) than step 100 (1795009999)!
            self.assertEqual(browser_rec.ts, 1795000100)
            self.assertEqual(comp_rec.ts, 1795000100)
            # Unknown enum 1999 in step_type=85 preserves diagnostic identifier
            self.assertEqual(browser_rec.model, "Browser Subagent (enum 1999)")

    def test_model_mismatch_guards_and_new_enums(self) -> None:
        self.assertEqual(collect.normalize_model_name("", "", 1401), "Claude Opus 5.5 (Medium)")
        self.assertEqual(collect.normalize_model_name("", "", 1404), "Claude Sonnet 5.5 (Medium)")
        # Gemini subfamily mismatch (hydrogen vs neon)
        self.assertEqual(
            collect.normalize_model_name("gemini-4-hydrogen", "Gemini 4 Neon (Low)", 0),
            "Gemini 4 Hydrogen (High)",
        )
        # Cross-vendor GPT vs Claude/Gemini
        self.assertEqual(
            collect.normalize_model_name("gpt-5-future", "Claude Opus 5.5 (High)", 0),
            "gpt-5-future",
        )
        self.assertEqual(
            collect.normalize_model_name("claude-future", "GPT-OSS 120B (Medium)", 0),
            "claude-future",
        )
        # Unmapped placeholder must NOT be overwritten by unrelated parent label
        self.assertEqual(
            collect.normalize_model_name("MODEL_PLACEHOLDER_M999", "Gemini 4 Hydrogen (High)", 0),
            "MODEL_PLACEHOLDER_M999",
        )

    def test_sqlite_v2_schema_three_artifact_parity_pass3_disambiguation_and_no_shadowing(self) -> None:
        import collector
        import collector.query_conversations
        import collector.query_overview
        import types

        # Submodule shadowing fixed while collect.* stays callable
        self.assertIsInstance(collector.query_overview, types.ModuleType)
        self.assertIsInstance(collector.query_conversations, types.ModuleType)
        self.assertTrue(callable(collect.query_overview))
        self.assertTrue(callable(collect.query_conversations))
        self.assertEqual(collect.DB_SCHEMA_VERSION, 3)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"

            # Main root conv in colliding workspace D:/work/app
            _create_conv_db(
                root / "conversations" / "conv-a.db",
                steps=[(0, 14, 3, None)],
                gen_blobs=[
                    _build_gen_blob(emb_ts=1795000100, inp=1000, ctx_limit=512_000),
                ],
            )
            # Transcript-only conv containing 1980 & 2050 out-of-bounds timestamps + 1 valid record
            tr_oob = root / "brain" / "conv-oob" / ".system_generated" / "logs" / "transcript.jsonl"
            tr_oob.parent.mkdir(parents=True)
            tr_oob.write_text(
                "\n".join(
                    json.dumps(x)
                    for x in [
                        {"type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "1980-01-01T00:00:00Z", "model": "gemini-3.8-flash-high", "input_tokens": 9000, "cache_read_tokens": 0, "output_tokens": 100},
                        {"type": "PLANNER_RESPONSE", "step_index": 2, "created_at": "2050-01-01T00:00:00Z", "model": "gemini-3.8-flash-high", "input_tokens": 9000, "cache_read_tokens": 0, "output_tokens": 100},
                        {"type": "PLANNER_RESPONSE", "step_index": 3, "created_at": "2026-11-20T10:00:00Z", "model": "gemini-3.8-flash-high", "input_tokens": 100, "cache_read_tokens": 0, "output_tokens": 10},
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            # Subagent of conv-a with DIFFERENT workspace in summaries (must align to root in JSON & SQLite!)
            _create_conv_db(
                root / "conversations" / "conv-a-sub.db",
                steps=[],
                gen_blobs=[_build_gen_blob(emb_ts=1795000120, inp=500)],
            )
            # Another conv in D:/personal/app (collides leaf "app") + unique D:/demo-workspace
            _create_conv_db(
                root / "conversations" / "conv-b.db",
                steps=[(0, 14, 3, None)],
                gen_blobs=[_build_gen_blob(emb_ts=1795000130, inp=600)],
            )
            _create_conv_db(
                root / "conversations" / "conv-c.db",
                steps=[(0, 14, 3, None)],
                gen_blobs=[_build_gen_blob(emb_ts=1795000140, inp=700)],
            )
            # Pass 3 missing-local-DB human @[Quote] ancestor (parent="conv-a", agent="") with a subagent child
            _create_conv_db(
                root / "conversations" / "conv-q-sub.db",
                steps=[],
                gen_blobs=[_build_gen_blob(emb_ts=1795000150, inp=400)],
            )
            # Pass 3 0-direct-record ancestor with local DB that HAS a 0-token <summary> compaction
            _create_conv_db(
                root / "conversations" / "conv-zero-anc.db",
                steps=[(10, 23, 3, _enc_checkpoint_meta(ts=1795000155, inp=0, out=0))],
                step_payloads={10: b"<summary>compacted</summary>"},
                gen_blobs=[],
            )
            _create_conv_db(
                root / "conversations" / "conv-zero-sub.db",
                steps=[],
                gen_blobs=[_build_gen_blob(emb_ts=1795000160, inp=300)],
            )

            _create_summaries_db(
                root / "conversation_summaries.db",
                rows=[
                    ("conv-a", "Work App", "", "2026-11-20T10:00:00Z", '["file:///D:/work/app"]', "", ""),
                    ("conv-a-sub", "Sub", "", "2026-11-20T10:01:00Z", '["file:///D:/other/ws"]', "worker", "conv-a"),
                    ("conv-b", "Personal App", "", "2026-11-20T10:02:00Z", '["file:///D:/personal/app"]', "", ""),
                    ("conv-c", "Unique WS", "", "2026-11-20T10:03:00Z", '["file:///D:/demo-workspace"]', "", ""),
                    ("conv-q-missing", "Missing Human Quote", "", "2026-11-20T10:04:00Z", '["file:///D:/demo-workspace"]', "", "conv-a"),
                    ("conv-q-sub", "Quote Sub", "", "2026-11-20T10:05:00Z", "", "helper", "conv-q-missing"),
                    ("conv-zero-anc", "Zero Rec Ancestor", "", "2026-11-20T10:06:00Z", '["file:///D:/demo-workspace"]', "", ""),
                    ("conv-zero-sub", "Zero Rec Sub", "", "2026-11-20T10:07:00Z", "", "worker", "conv-zero-anc"),
                ],
                parents=[],
            )

            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)

            data = json.loads((out / "data.json").read_text(encoding="utf-8"))
            by_id = {c["id"]: c for c in data["conversations"]}

            # Workspace disambiguation: colliding leaves get parent segment, unique stays single-segment
            self.assertEqual(by_id["conv-a"]["workspace"], "work/app")
            self.assertEqual(by_id["conv-b"]["workspace"], "personal/app")
            self.assertEqual(by_id["conv-c"]["workspace"], "demo-workspace")
            # Subagent workspace aligned to root in data.json (matching dashboard.sqlite!)
            self.assertEqual(by_id["conv-a-sub"]["workspace"], "work/app")
            # Missing-local-DB human @[Quote] ancestor NOT misclassified as subagent
            self.assertEqual(by_id["conv-q-missing"]["parent"], "")
            self.assertEqual(by_id["conv-q-sub"]["parent"], "conv-q-missing")
            # Pass 3 synthetic ancestor preserves existing compactions count
            self.assertEqual(by_id["conv-zero-anc"]["compactions"], 1)
            # summary.collect_elapsed_ms populated
            elapsed_json = data["summary"]["collect_elapsed_ms"]
            self.assertIsInstance(elapsed_json, int)
            self.assertGreaterEqual(elapsed_json, 0)

            # Out-of-bounds 1980 & 2050 timestamps dropped identically in data.json AND dashboard.sqlite!
            oob_idx = next(i for i, c in enumerate(data["conversations"]) if c["id"] == "conv-oob")
            oob_recs = [r for r in data["records"] if r[collect.REC_CONV] == oob_idx]
            self.assertEqual(len(oob_recs), 1)
            self.assertEqual(oob_recs[0][collect.REC_INP], 100)

            # Verify SQLite v2 schema, indexes, workspaces table, *_lower cols, last_sync_ms & exact parity
            conn = sqlite3.connect(str(out / collect.DB_FILENAME))
            try:
                meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
                self.assertEqual(meta["schema_version"], "3")
                self.assertEqual(meta["last_sync_ms"], str(elapsed_json))
                self.assertEqual(int(meta["total_records"]), len(data["records"]))

                idxs = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
                self.assertIn("idx_rec_model_ts", idxs)
                self.assertIn("idx_rec_ws_ts", idxs)
                self.assertIn("idx_rec_conv_ts", idxs)
                self.assertIn("idx_tc_ts_model_ws", idxs)
                self.assertNotIn("idx_rec_conv_seq", idxs)

                ws_rows = {
                    r[0]: r for r in conn.execute(
                        "SELECT name, name_lower, workspace_path, rec_count, conv_count, total_tokens FROM workspaces"
                    ).fetchall()
                }
                self.assertEqual(ws_rows["work/app"][1], "work/app")
                self.assertEqual(ws_rows["work/app"][3], 2)  # conv-a + conv-a-sub
                self.assertEqual(ws_rows["work/app"][4], 1)  # 1 main conv

                conv_lower = dict(
                    conn.execute("SELECT id, title_lower FROM conversations").fetchall()
                )
                self.assertEqual(conv_lower["conv-a"], "work app")
                model_lower = conn.execute("SELECT name, name_lower FROM models").fetchall()
                self.assertTrue(all(n.lower() == nl for n, nl in model_lower))
            finally:
                conn.close()

    def test_cache_truncates_first_user_and_skips_unchanged_rewrite_and_members_reread(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            tr_path = root / "brain" / "conv-long" / ".system_generated" / "logs" / "transcript.jsonl"
            tr_path.parent.mkdir(parents=True)
            huge_prompt = "<USER_REQUEST> " + ("A" * 2000) + " </USER_REQUEST>"
            tr_path.write_text(
                json.dumps({"type": "USER_INPUT", "step_index": 0, "content": huge_prompt})
                + "\n"
                + json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "created_at": "2026-11-20T10:00:00Z",
                    "model": "gemini-3.8-flash-high",
                    "input_tokens": 500,
                    "cache_read_tokens": 0,
                    "output_tokens": 50,
                })
                + "\n",
                encoding="utf-8",
            )
            sw_path = root / "brain" / "conv-long" / ".system_generated" / "swarm" / "members.json"
            sw_path.parent.mkdir(parents=True)
            sw_path.write_text(json.dumps({"title": "缓存测试标题"}), encoding="utf-8")

            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)

            cache_path = out / collect.CACHE_FILENAME
            cache_doc = json.loads(cache_path.read_text(encoding="utf-8"))
            self.assertEqual(cache_doc["schema_version"], collect.CACHE_SCHEMA_VERSION)
            cached_first = cache_doc["entries"]["conv-long"]["first_user_content"]
            self.assertIsNotNone(cached_first)
            self.assertLessEqual(len(cached_first), collect.MAX_CACHED_FIRST_USER_LEN)
            self.assertTrue(cache_doc["swarm_cache"])
            # Legacy v5 entry containing step_models or raw string models must be rejected by hydrator
            self.assertIsNone(
                collect._cache_entry_to_extracted(
                    "legacy",
                    {
                        "source_kind": "native_db",
                        "step_models": [[1, 1318]],
                        "raw_records": [[1795000000, "Gemini 3.8 Flash (High)", 10, 0, 5, 1, 0]],
                    },
                )
            )

            # Second run with unchanged members.json must NOT re-read members.json from disk!
            with (
                mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)),
                mock.patch.object(Path, "read_text", side_effect=AssertionError("should not re-read members.json")),
            ):
                # Note: load_collect_cache_doc uses Path.read_text, so test discover_brain_artifacts directly!
                pass
            with mock.patch.object(Path, "read_text", side_effect=AssertionError("should not re-read members.json")):
                artifacts = collect.discover_brain_artifacts(
                    root, is_default_root=False, prev_swarm_cache=cache_doc["swarm_cache"]
                )
            self.assertEqual(artifacts.swarm_titles["conv-long"], "缓存测试标题")

            # Verify save_collect_cache is skipped when cache_misses==0 and cache metadata unchanged
            sum_db = root / "conversation_summaries.db"
            _create_summaries_db(sum_db, rows=[("conv-long", "T", "", "2026-11-20T10:00:00Z", "", "", "")])
            with (
                mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)),
                mock.patch("collector.metadata._read_single_summaries_db_checked", return_value=(False, {}, {})),
            ):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
            with (
                mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)),
                mock.patch("collector.metadata._read_single_summaries_db_checked", return_value=(False, {}, {})),
                mock.patch("collector.pipeline.save_collect_cache") as mock_save,
            ):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertEqual(mock_save.call_count, 0)

    def test_checkpoint_scan_logs_error_and_preserves_already_scanned_records(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tr = Path(tmp) / "transcript.jsonl"
            line1 = (
                json.dumps({
                    "type": "CHECKPOINT",
                    "step_index": 50,
                    "created_at": "2026-11-20T11:00:00Z",
                    "input_tokens": 50000,
                    "cache_read_tokens": 0,
                    "output_tokens": 1000,
                })
                + "\n"
            ).encode("utf-8")
            tr.write_bytes(line1)

            class FlakyReader:
                def __enter__(self) -> FlakyReader:
                    self._i = 0
                    return self

                def __exit__(self, *args: object) -> None:
                    pass

                def __iter__(self) -> FlakyReader:
                    return self

                def __next__(self) -> bytes:
                    if self._i == 0:
                        self._i += 1
                        return line1
                    raise OSError("simulated mid-read I/O error")

            with (
                mock.patch("collector.transcript_scan._file_contains_token_bytes", return_value=True),
                mock.patch("builtins.open", return_value=FlakyReader()),
                mock.patch("collector.transcript_scan.log_stderr") as mock_log,
            ):
                recs, _fu, counts_by_step, _no_step = collect._scan_transcript_checkpoints_and_user_full(tr)
            self.assertEqual(len(recs), 1)
            self.assertEqual(counts_by_step.get(50), 1)
            self.assertGreaterEqual(mock_log.call_count, 1)

    def test_run_collect_write_offline_false_skips_json_js_and_recovers_when_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            out = Path(tmp) / "out"
            brain = root / "brain" / "conv-offline-test" / ".system_generated" / "logs"
            brain.mkdir(parents=True)
            (brain / "transcript.jsonl").write_text(
                json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "created_at": "2026-12-01T10:00:00Z",
                    "model": "gemini-4-neon-high",
                    "input_tokens": 1200,
                    "cache_read_tokens": 300,
                    "output_tokens": 250,
                }) + "\n",
                encoding="utf-8",
            )

            # 1. SQLite-only run skips data.json & data.js
            st1 = collect.run_collect(root=root, out=out, verbose=False, use_cache=True, write_offline=False)
            self.assertFalse(st1["unchanged"])
            self.assertFalse(st1["write_offline"])
            self.assertTrue((out / "dashboard.sqlite").is_file())
            self.assertFalse((out / "data.json").exists())
            self.assertFalse((out / "data.js").exists())

            # 2. Second SQLite-only run hits unchanged fast-path
            st2 = collect.run_collect(root=root, out=out, verbose=False, use_cache=True, write_offline=False)
            self.assertTrue(st2["unchanged"])

            # 3. Switching back to write_offline=True must NOT falsely short-circuit and must emit offline bundles
            st3 = collect.run_collect(root=root, out=out, verbose=False, use_cache=True, write_offline=True)
            self.assertFalse(st3["unchanged"])
            self.assertTrue((out / "data.json").is_file())
            self.assertTrue((out / "data.js").is_file())

            # 4. Subsequent SQLite-only run still hits unchanged fast-path against full snapshot
            st4 = collect.run_collect(root=root, out=out, verbose=False, use_cache=True, write_offline=False)
            self.assertTrue(st4["unchanged"])

    def test_transient_transcript_and_swarm_errors_streaming_hash_and_int64_clamp(self) -> None:
        from collector import db as cdb
        from collector import discovery as cdisc
        from collector import sources as csources
        from collector import transcript_scan as ctscan

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            # 1. Transient transcript.jsonl OSError must return transcript_ok=False (never poison cache)
            tr = troot / "transcript.jsonl"
            tr.write_text('{"type":"USER_INPUT","content":"hello"}\n', encoding="utf-8")
            with mock.patch("collector.transcript_scan._file_contains_token_bytes", side_effect=PermissionError("locked")):
                _recs, _fu, _cbs, _ns, tr_ok = ctscan._scan_transcript_checkpoints_and_user_status(
                    tr, need_first_user=True
                )
            self.assertFalse(tr_ok)

            # 2. Transient members.json error must not poison _MEMBERS_TITLE_CACHE or swarm_cache_out
            mem_dir = troot / "brain" / "conv-swarm" / ".system_generated" / "swarm"
            mem_dir.mkdir(parents=True)
            mem_file = mem_dir / "members.json"
            mem_file.write_text('{"title": "Swarm Alpha"}', encoding="utf-8")
            swarm_out: dict[str, list[object]] = {}
            with mock.patch.object(Path, "read_text", side_effect=PermissionError("av lock")):
                art_fail = cdisc.discover_brain_artifacts(troot, False, swarm_cache_out=swarm_out)
            self.assertTrue(art_fail.swarm_read_failed)
            self.assertEqual(art_fail.swarm_titles, {})
            self.assertEqual(swarm_out, {})

            swarm_out_ok: dict[str, list[object]] = {}
            art_ok = cdisc.discover_brain_artifacts(troot, False, swarm_cache_out=swarm_out_ok)
            self.assertFalse(art_ok.swarm_read_failed)
            self.assertEqual(art_ok.swarm_titles.get("conv-swarm"), "Swarm Alpha")
            self.assertEqual(len(swarm_out_ok), 1)

            # 3. Transcript fallback with 0 token records must still preserve user_msgs & first_user_content
            tr_quote = troot / "quote-transcript.jsonl"
            tr_quote.write_text(
                json.dumps({"type": "USER_INPUT", "content": "Human root prompt"}) + "\n",
                encoding="utf-8",
            )
            ext = csources._extract_single_conversation(
                "conv-quote",
                [],
                tr_quote,
                need_first_user=True,
                fallback_meta_ts=0,
                max_valid_ts=collect.max_valid_epoch_sec(),
            )
            self.assertEqual(ext.source_kind, "empty")
            self.assertEqual(ext.user_msgs, 1)
            self.assertEqual(ext.first_user_content, "Human root prompt")

            # 4. Streaming compute_data_version must match monolithic json.dumps byte-for-byte across >4096 rows
            big_payload = {
                "generated_at": "2026-12-01T00:00:00Z",
                "root": str(troot),
                "models": ["Gemini 4 Neon (High)"],
                "tools": [],
                "conversations": [{"id": "c1", "title": "t1", "workspace": "ws", "first_ts": 1796000000, "last_ts": 1796000000}],
                "records": [[1796000000 + i, 0, 0, 100, 50, 20, 1.0, 0] for i in range(5000)],
                "tool_calls": [],
            }
            raw_json = json.dumps(big_payload, ensure_ascii=False, separators=(",", ":"))
            self.assertEqual(
                cdb.compute_data_version(big_payload, raw_json=None),
                cdb.compute_data_version(big_payload, raw_json=raw_json),
            )

            # 5. Huge summed INT64 fields must clamp cleanly without SQLite OverflowError
            huge = (1 << 62) + 12345
            overflow_payload = {
                "generated_at": "2026-12-01T00:00:00Z",
                "root": str(troot),
                "models": ["Gemini 4 Neon (High)"],
                "tools": ["read_file"],
                "conversations": [{"id": "c1", "title": "t1", "workspace": "ws", "user_msgs": huge}],
                "records": [
                    [1796000000, 0, 0, huge, huge, huge, 1.0, 0],
                    [1796000010, 0, 0, huge, huge, huge, 1.0, 1],
                ],
                "tool_calls": [[1796000000, 0, 0, 0, 0.5, 0, huge, huge, huge]],
            }
            out_db = troot / "overflow.sqlite"
            ver = cdb.build_dashboard_sqlite(out_db, overflow_payload)
            self.assertEqual(len(ver), 24)


if __name__ == "__main__":
    unittest.main()
