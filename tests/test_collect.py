#!/usr/bin/env python3
"""Entrypoint test suite for collect.py & collector/** (re-exports modular suites)."""

from __future__ import annotations

import unittest

from tests.suites.collect_audit_ingest_fixes import IngestAuditFixTests
from tests.suites.collect_audit_proto_db import AuditProtoAndDiscoveryRegressionTests
from tests.suites.collect_audit_resilience import AuditResilienceAndOfflineModeTests
from tests.suites.collect_audit_schema_cache import AuditSchemaAndCacheRegressionTests
from tests.suites.collect_compaction_subagent import CompactionBrowserAndSubagentTests
from tests.suites.collect_e2e_cache import EndToEndTitlesCacheAndDiscoveryTests
from tests.suites.collect_incremental_ingest import (
    DiscoveryAndMetadataHashTests,
    SinglePassAndIncrementalExtractTests,
)
from tests.suites.collect_incremental_storage import IncrementalStorageAndCacheTests
from tests.suites.collect_models_proto import ModelNormalizationTests, ProtobufAndTimestampTests
from tests.suites.collect_native_decode_safety import NativeDecodeSafetyTests
from tests.suites.collect_snapshot import CollectionSnapshotTests
from tests.suites.collect_sqlite_io_safety import SqliteIoSafetyTests
from tests.suites.collect_transcript_rewind import TranscriptRewindTests

__all__ = [
    "AuditProtoAndDiscoveryRegressionTests",
    "AuditResilienceAndOfflineModeTests",
    "AuditSchemaAndCacheRegressionTests",
    "CollectionSnapshotTests",
    "CompactionBrowserAndSubagentTests",
    "DiscoveryAndMetadataHashTests",
    "EndToEndTitlesCacheAndDiscoveryTests",
    "IncrementalStorageAndCacheTests",
    "IngestAuditFixTests",
    "ModelNormalizationTests",
    "NativeDecodeSafetyTests",
    "ProtobufAndTimestampTests",
    "SinglePassAndIncrementalExtractTests",
    "SqliteIoSafetyTests",
    "TranscriptRewindTests",
]

if __name__ == "__main__":
    unittest.main()
