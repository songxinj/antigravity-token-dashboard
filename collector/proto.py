"""Compatibility facade re-exporting strict Protobuf wire-format parsers from `collector.core.proto`."""

from __future__ import annotations

from collector.core.proto import (
    _read_varint_strict,
    decode_proto_str,
    extract_step_indices,
    parse_duration_sec,
    parse_fields,
    parse_fields_and_repeated_varints,
    parse_timestamp_sec,
    proto_nonneg_int,
    read_varint,
    to_signed_int64,
)

__all__ = [
    "_read_varint_strict",
    "decode_proto_str",
    "extract_step_indices",
    "parse_duration_sec",
    "parse_fields",
    "parse_fields_and_repeated_varints",
    "parse_timestamp_sec",
    "proto_nonneg_int",
    "read_varint",
    "to_signed_int64",
]
