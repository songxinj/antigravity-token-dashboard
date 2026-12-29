"""Unit and HTTP integration tests for `server_core.quota` and `/api/quota*` endpoints."""

from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
from server_core import atomic_io
from server_core import quota as squota
from server_core import quota_parse as squota_parse
from server_core import settings as ssettings
from tests.suites.server_pricing_bundle import ServerPricingBase


def _sample_agy_stdout() -> bytes:
    doc = {
        "status": "SUCCESS",
        "command": {
            "name": "usage",
            "data": {
                "description": "Within each group, models share a weekly limit and a 5-hour limit.",
                "groups": [
                    {
                        "name": "Gemini Models",
                        "description": "Models within this group: Gemini Neon, Gemini Helium",
                        "buckets": [
                            {
                                "id": "gemini-weekly",
                                "name": "Weekly Limit Remaining",
                                "description": "Refreshes soon.",
                                "window": "weekly",
                                "remaining_fraction": 0.56804,
                                "reset_time": "2026-12-27T03:14:31Z",
                            },
                            {
                                "id": "gemini-5h",
                                "name": "Five Hour Limit Remaining",
                                "description": "Refreshes in 4h.",
                                "window": "5h",
                                "remaining_fraction": 0.36381,
                                "reset_time": "2026-12-26T09:04:00Z",
                            },
                        ],
                    },
                    {
                        "name": "Claude and GPT models",
                        "description": "Claude Opus 5.5, Claude Sonnet 5.5",
                        "buckets": [
                            {
                                "id": "3p-weekly",
                                "name": "Weekly Limit Remaining",
                                "window": "weekly",
                                "remaining_fraction": 0.95977,
                                "reset_time": "2026-12-30T15:20:32Z",
                            },
                            {
                                "id": "3p-5h",
                                "name": "Five Hour Limit Remaining",
                                "window": "5h",
                                "remaining_fraction": 1,
                            },
                        ],
                    },
                ],
            },
        },
    }
    return json.dumps(doc, ensure_ascii=False).encode("utf-8")


class QuotaServiceUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        squota.clear_quota_state()
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.out_dir = Path(self.tmp_dir.name) / "data"
        self.out_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        squota.clear_quota_state()
        self.tmp_dir.cleanup()

    def test_unavailable_when_agy_missing(self) -> None:
        with mock.patch.object(squota, "find_agy_executable", return_value=None):
            snap = squota.get_quota_snapshot(self.out_dir)
            self.assertTrue(snap["ok"])
            self.assertFalse(snap["available"])
            self.assertEqual(snap["status"], "unavailable")
            self.assertEqual(snap["groups"], [])

            ref = squota.refresh_quota(self.out_dir, force=True)
            self.assertFalse(ref["available"])
            self.assertEqual(ref["status"], "unavailable")

    def test_cold_nonblocking_load_window_order_disk_cache_and_stale_refresh(self) -> None:
        calls = {"n": 0}
        gate = threading.Event()
        clock = {"now": 1000.0}

        def fake_runner(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[bytes]:
            calls["n"] += 1
            self.assertEqual(cmd[1:], ["usage", "--json"])
            gate.wait(timeout=2.0)
            return subprocess.CompletedProcess(cmd, 0, stdout=_sample_agy_stdout(), stderr=b"")

        # 1. Cold cache returns loading immediately without blocking
        loading = squota.get_quota_snapshot(
            self.out_dir, which_fn=lambda _: "/fake/agy", runner=fake_runner, now_fn=lambda: clock["now"]
        )
        self.assertEqual(loading["status"], "loading")
        self.assertTrue(loading["available"])
        self.assertTrue(loading["refreshing"])
        self.assertEqual(loading["groups"], [])

        # Release background worker and wait for sync completion
        gate.set()
        done = squota.refresh_quota(
            self.out_dir, force=True, which_fn=lambda _: "/fake/agy", runner=fake_runner, now_fn=lambda: clock["now"]
        )
        self.assertEqual(done["status"], "ok")
        self.assertFalse(done["refreshing"])
        self.assertFalse(done["stale"])
        self.assertEqual(len(done["groups"]), 2)
        # 5h bucket MUST be sorted before weekly bucket within every group
        for grp in done["groups"]:
            self.assertEqual([b["window"] for b in grp["buckets"]], ["5h", "weekly"])
        self.assertAlmostEqual(done["groups"][0]["buckets"][0]["remaining_fraction"], 0.36381, places=5)
        self.assertEqual(done["groups"][1]["buckets"][0]["remaining_fraction"], 1.0)
        self.assertTrue((self.out_dir / squota.QUOTA_CACHE_FILENAME).is_file())

        # 2. Disk cache survives memory reset and marks stale after TTL
        squota.clear_quota_state()
        clock["now"] = 1070.0
        gate.clear()
        stale_snap = squota.get_quota_snapshot(
            self.out_dir, which_fn=lambda _: "/fake/agy", runner=fake_runner, now_fn=lambda: clock["now"]
        )
        self.assertEqual(stale_snap["status"], "ok")
        self.assertTrue(stale_snap["stale"])
        self.assertFalse(stale_snap["refreshing"])
        self.assertEqual(len(stale_snap["groups"]), 2)
        gate.set()
        # Sync or opening the popover explicitly requests a refresh.
        settled = squota.refresh_quota(
            self.out_dir, force=False, which_fn=lambda _: "/fake/agy", runner=fake_runner, now_fn=lambda: clock["now"]
        )
        self.assertFalse(settled["refreshing"])
        self.assertEqual(settled["fetched_at"], 1070)
        with mock.patch.object(squota, "find_agy_executable", return_value=None):
            offline = squota.get_quota_snapshot(self.out_dir)
        self.assertTrue(offline["stale"])
        self.assertFalse(offline["available"])
        self.assertEqual(offline["groups"], settled["groups"])

    def test_singleflight_coalescing_cooldown_and_error_sanitization(self) -> None:
        calls = {"n": 0}
        clock = {"now": 2000.0}
        barrier = threading.Barrier(3)

        def slow_runner(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[bytes]:
            calls["n"] += 1
            time.sleep(0.06)
            return subprocess.CompletedProcess(cmd, 0, stdout=_sample_agy_stdout(), stderr=b"")

        results: list[dict[str, object]] = []

        def worker() -> None:
            barrier.wait()
            results.append(
                squota.refresh_quota(
                    self.out_dir, force=True, which_fn=lambda _: "/fake/agy",
                    runner=slow_runner, now_fn=lambda: clock["now"],
                )
            )

        threads = [threading.Thread(target=worker) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=3.0)
        self.assertEqual(calls["n"], 1, "SingleFlight must coalesce concurrent refreshes")
        self.assertEqual(len(results), 3)
        self.assertTrue(all(r["status"] == "ok" for r in results))

        # Cooldown throttles non-forced refresh within 10s
        clock["now"] = 2005.0
        throttled = squota.refresh_quota(
            self.out_dir, force=False, which_fn=lambda _: "/fake/agy",
            runner=slow_runner, now_fn=lambda: clock["now"],
        )
        self.assertTrue(throttled["throttled"])
        self.assertEqual(calls["n"], 1)

        # Error with no cache returns sanitized error message
        squota.clear_quota_state()
        (self.out_dir / squota.QUOTA_CACHE_FILENAME).unlink(missing_ok=True)

        def fail_runner(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[bytes]:
            raise RuntimeError("secret C:\\Users\\alice_private_name failure")

        err_res = squota.refresh_quota(
            self.out_dir, force=True, which_fn=lambda _: "/fake/agy",
            runner=fail_runner, now_fn=lambda: clock["now"],
        )
        self.assertEqual(err_res["status"], "error")
        self.assertNotIn("alice_private_name", json.dumps(err_res, ensure_ascii=False))

    def test_run_agy_usage_popen_process_tree_timeout_cleanup_and_custom_runner(self) -> None:
        # 1. Windows default runner uses Popen + CREATE_NEW_PROCESS_GROUP and taskkill /T /F on timeout
        win_popen_kwargs: dict[str, object] = {}
        win_taskkill_calls: list[list[str]] = []

        class _FakeTimeoutProc:
            def __init__(self, pid: int) -> None:
                self.pid = pid
                self.returncode = None
                self.stdout = io.BytesIO(b"")
                self.stderr = io.BytesIO(b"")
                self.stdin = None
                self.killed = False
                self._comm_calls = 0

            def communicate(self, timeout: float | None = None) -> tuple[bytes, bytes]:
                self._comm_calls += 1
                if self._comm_calls == 1:
                    raise subprocess.TimeoutExpired(["agy", "usage", "--json"], timeout or 1.0)
                return b"", b""

            def poll(self) -> int | None:
                return None if not self.killed else -9

            def kill(self) -> None:
                self.killed = True

            def wait(self, timeout: float | None = None) -> int:
                return -9

        win_proc = _FakeTimeoutProc(43210)

        def fake_win_popen(cmd: list[str], **kw: object) -> _FakeTimeoutProc:
            win_popen_kwargs.update(kw)
            return win_proc

        def fake_taskkill(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[bytes]:
            win_taskkill_calls.append(list(cmd))
            win_proc.killed = True
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

        expected_grp = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        expected_no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        with (
            mock.patch.object(os, "name", "nt"),
            mock.patch.object(subprocess, "CREATE_NEW_PROCESS_GROUP", expected_grp, create=True),
            mock.patch.object(subprocess, "CREATE_NO_WINDOW", expected_no_win, create=True),
            mock.patch.object(subprocess, "Popen", side_effect=fake_win_popen),
            mock.patch.object(subprocess, "run", side_effect=fake_taskkill),
        ):
            with self.assertRaises(subprocess.TimeoutExpired):
                squota_parse.run_agy_usage("/fake/agy", runner=subprocess.run, timeout=0.2)

        self.assertTrue(int(win_popen_kwargs["creationflags"]) & expected_grp)
        self.assertTrue(int(win_popen_kwargs["creationflags"]) & expected_no_win)
        self.assertEqual(win_popen_kwargs["shell"], False)
        self.assertIs(win_popen_kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(win_taskkill_calls, [["taskkill", "/T", "/F", "/PID", "43210"]])
        self.assertTrue(win_proc.stdout.closed)
        self.assertTrue(win_proc.stderr.closed)

        # 2. POSIX default runner uses start_new_session=True and os.killpg on timeout
        posix_popen_kwargs: dict[str, object] = {}
        killpg_calls: list[tuple[int, int]] = []
        posix_proc = _FakeTimeoutProc(54321)

        def fake_posix_popen(cmd: list[str], **kw: object) -> _FakeTimeoutProc:
            posix_popen_kwargs.update(kw)
            return posix_proc

        def fake_killpg(pgid: int, sig: int) -> None:
            killpg_calls.append((pgid, sig))
            posix_proc.killed = True

        with (
            mock.patch.object(os, "name", "posix"),
            mock.patch.object(os, "killpg", side_effect=fake_killpg, create=True),
            mock.patch.object(subprocess, "Popen", side_effect=fake_posix_popen),
        ):
            with self.assertRaises(subprocess.TimeoutExpired):
                squota_parse.run_agy_usage("/fake/agy", runner=subprocess.run, timeout=0.2)

        self.assertTrue(posix_popen_kwargs.get("start_new_session"))
        self.assertIs(posix_popen_kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(len(killpg_calls), 1)
        self.assertEqual(killpg_calls[0][0], 54321)
        self.assertTrue(posix_proc.stdout.closed)
        self.assertTrue(posix_proc.stderr.closed)

        # 3. Custom runner branch is preserved without invoking subprocess.Popen
        custom_calls: list[tuple[list[str], dict[str, object]]] = []

        def custom_runner(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[bytes]:
            custom_calls.append((list(cmd), dict(kw)))
            return subprocess.CompletedProcess(cmd, 0, stdout=_sample_agy_stdout(), stderr=b"")

        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("custom runner must not use Popen")):
            desc, groups = squota_parse.run_agy_usage("/fake/agy", runner=custom_runner, timeout=3.5)
        self.assertTrue(desc)
        self.assertEqual(len(groups), 2)
        self.assertEqual(custom_calls[0][0], ["/fake/agy", "usage", "--json"])
        self.assertEqual(custom_calls[0][1]["capture_output"], True)
        self.assertEqual(custom_calls[0][1]["timeout"], 3.5)

    def test_shared_atomic_io_reexports_retry_and_temp_cleanup(self) -> None:
        self.assertIs(squota_parse._replace_atomic, atomic_io.replace_atomic)
        self.assertIs(ssettings._replace_atomic, atomic_io.replace_atomic)

        src = self.out_dir / "src.tmp"
        dst = self.out_dir / "dst.json"
        src.write_text('{"ok": true}\n', encoding="utf-8")

        attempts = {"n": 0}
        real_replace = os.replace

        def flaky_replace(a: Path, b: Path) -> None:
            attempts["n"] += 1
            if attempts["n"] < 3:
                raise PermissionError("locked")
            real_replace(a, b)

        slept: list[float] = []
        with mock.patch.object(os, "replace", side_effect=flaky_replace):
            atomic_io.replace_atomic(src, dst, max_attempts=5, sleep_fn=slept.append)
        self.assertEqual(attempts["n"], 3)
        self.assertEqual(len(slept), 2)
        self.assertEqual(dst.read_text(encoding="utf-8"), '{"ok": true}\n')

        # Non-transient OSError must fail immediately without retrying
        slept_err: list[float] = []
        with mock.patch.object(os, "replace", side_effect=FileNotFoundError("missing")):
            with self.assertRaises(FileNotFoundError):
                atomic_io.replace_atomic(src, dst, max_attempts=4, sleep_fn=slept_err.append)
        self.assertEqual(slept_err, [])

        # write_text_atomic cleans up sibling .tmp file on replace failure
        target = self.out_dir / "clean_fail.json"
        with self.assertRaises(PermissionError):
            atomic_io.write_text_atomic(
                target,
                '{"x": 1}\n',
                replace_fn=lambda _s, _d: (_ for _ in ()).throw(PermissionError("denied")),
            )
        leftovers = list(self.out_dir.glob(".clean_fail.json.*.tmp"))
        self.assertEqual(leftovers, [])

    def test_quota_nonfinite_fetched_at_bom_tolerance_and_thread_start_rollback(self) -> None:
        cache_file = self.out_dir / squota.QUOTA_CACHE_FILENAME

        # 1. Non-finite fetched_at (NaN / Infinity / -Infinity) degrades to None cleanly
        for bad_raw in ('{"fetched_at": NaN, "groups": []}', '{"fetched_at": Infinity, "groups": []}', '{"fetched_at": -Infinity, "groups": []}'):
            cache_file.write_text(bad_raw, encoding="utf-8")
            self.assertIsNone(squota_parse.read_disk_cache(cache_file), msg=bad_raw)

        # 2. UTF-8 BOM tolerance on quota_cache.json, agy usage stdout, and settings.json
        bom_cache = b"\xef\xbb\xbf" + json.dumps(
            {"fetched_at": 1798000100, "description": "bom-ok", "groups": []}
        ).encode("utf-8")
        cache_file.write_bytes(bom_cache)
        loaded_cache = squota_parse.read_disk_cache(cache_file)
        assert loaded_cache is not None
        self.assertEqual(loaded_cache["fetched_at"], 1798000100)
        self.assertEqual(loaded_cache["description"], "bom-ok")

        desc_bom, groups_bom = squota_parse.parse_agy_usage_output(b"\xef\xbb\xbf" + _sample_agy_stdout())
        self.assertTrue(desc_bom)
        self.assertEqual(len(groups_bom), 2)

        settings_file = self.out_dir / ssettings.SETTINGS_FILENAME
        settings_file.write_bytes(b'\xef\xbb\xbf{"ui": {"theme": "light", "pageSize": 50}}\n')
        exists, loaded_settings = ssettings.read_settings(self.out_dir)
        self.assertTrue(exists)
        self.assertEqual(loaded_settings["ui"]["theme"], "light")
        self.assertEqual(loaded_settings["ui"]["pageSize"], 50)

        # 3. Thread.start() failure rolls back refreshing/inflight_event so subsequent refreshes are not wedged
        squota.clear_quota_state()
        cache_file.unlink(missing_ok=True)
        with mock.patch.object(threading.Thread, "start", side_effect=RuntimeError("cannot start thread")):
            with self.assertRaises(RuntimeError):
                squota.refresh_quota(
                    self.out_dir, force=True, which_fn=lambda _: "/fake/agy",
                    runner=lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, stdout=_sample_agy_stdout(), stderr=b""),
                )
        resolved = self.out_dir.resolve()
        st = squota._STATES[resolved]
        self.assertFalse(st.refreshing)
        self.assertIsNone(st.inflight_event)
        # Subsequent refresh succeeds cleanly
        recovered = squota.refresh_quota(
            self.out_dir, force=True, which_fn=lambda _: "/fake/agy",
            runner=lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, stdout=_sample_agy_stdout(), stderr=b""),
        )
        self.assertEqual(recovered["status"], "ok")

    def test_transient_agy_timeout_and_auth_error_retry_recovery_and_error_cooldown(self) -> None:
        clock = {"now": 3000.0}

        # 1. Attempt 1 raises TimeoutExpired -> attempt 2 succeeds within total budget
        timeout_calls: list[float] = []

        def flaky_timeout_runner(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[bytes]:
            timeout_calls.append(float(kw["timeout"]))
            if len(timeout_calls) == 1:
                raise subprocess.TimeoutExpired(cmd, float(kw["timeout"]))
            return subprocess.CompletedProcess(cmd, 0, stdout=_sample_agy_stdout(), stderr=b"")

        with mock.patch.object(squota, "QUOTA_RETRY_DELAY_SEC", 0.0):
            res_to = squota.refresh_quota(
                self.out_dir, force=True, which_fn=lambda _: "/fake/agy",
                runner=flaky_timeout_runner, now_fn=lambda: clock["now"], timeout=20.0,
            )
        self.assertEqual(len(timeout_calls), 2)
        self.assertEqual(res_to["status"], "ok")
        self.assertFalse(res_to["stale"])
        self.assertNotIn("error", res_to)
        self.assertEqual(res_to["fetched_at"], 3000)

        # 2. Attempt 1 exits rc=1 ("Error: timed out waiting for authentication") -> attempt 2 recovers
        auth_calls = {"n": 0}
        clock["now"] = 3100.0

        def flaky_auth_runner(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[bytes]:
            auth_calls["n"] += 1
            if auth_calls["n"] == 1:
                return subprocess.CompletedProcess(
                    cmd, 1, stdout=b"", stderr=b"Error: timed out waiting for authentication\n"
                )
            return subprocess.CompletedProcess(cmd, 0, stdout=_sample_agy_stdout(), stderr=b"")

        with mock.patch.object(squota, "QUOTA_RETRY_DELAY_SEC", 0.0):
            res_auth = squota.refresh_quota(
                self.out_dir, force=True, which_fn=lambda _: "/fake/agy",
                runner=flaky_auth_runner, now_fn=lambda: clock["now"], timeout=20.0,
            )
        self.assertEqual(auth_calls["n"], 2)
        self.assertEqual(res_auth["status"], "ok")
        self.assertEqual(res_auth["fetched_at"], 3100)
        self.assertNotIn("error", res_auth)

        # 3. AgyCommandError captures stderr summary internally while HTTP/snapshot output stays sanitized
        with self.assertRaises(squota_parse.AgyCommandError) as err_ctx:
            squota_parse.run_agy_usage(
                "/fake/agy",
                runner=lambda cmd, **_kw: subprocess.CompletedProcess(
                    cmd, 1, stdout=b"", stderr=b"Error: timed out waiting for authentication\n"
                ),
            )
        self.assertEqual(err_ctx.exception.returncode, 1)
        self.assertIn("timed out waiting for authentication", str(err_ctx.exception))

        # 4. Persistent failure right after fresh cache preserves error during failure cooldown, then retries
        fail_calls = {"n": 0}
        clock["now"] = 3102.0  # cached snapshot is only 2s old (< 10s cooldown)

        def persistent_fail_runner(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[bytes]:
            fail_calls["n"] += 1
            return subprocess.CompletedProcess(
                cmd, 1, stdout=b"", stderr=b"Error: timed out waiting for authentication\n"
            )

        with mock.patch.object(squota, "QUOTA_RETRY_DELAY_SEC", 0.0):
            failed = squota.refresh_quota(
                self.out_dir, force=True, which_fn=lambda _: "/fake/agy",
                runner=persistent_fail_runner, now_fn=lambda: clock["now"], timeout=20.0,
            )
        self.assertEqual(fail_calls["n"], 2)
        self.assertEqual(failed["status"], "ok")
        self.assertTrue(failed["stale"])
        self.assertIn("error", failed)
        self.assertNotIn("authentication", failed["error"])

        # Within failure cooldown (3s later), throttled response MUST preserve stale=True and error
        clock["now"] = 3105.0
        throttled = squota.refresh_quota(
            self.out_dir, force=False, which_fn=lambda _: "/fake/agy",
            runner=persistent_fail_runner, now_fn=lambda: clock["now"], timeout=20.0,
        )
        self.assertTrue(throttled["throttled"])
        self.assertTrue(throttled["stale"])
        self.assertEqual(throttled["error"], failed["error"])
        self.assertEqual(fail_calls["n"], 2)

        # After failure cooldown elapses, non-forced refresh retries and clears error
        clock["now"] = 3113.0
        with mock.patch.object(squota, "QUOTA_RETRY_DELAY_SEC", 0.0):
            recovered2 = squota.refresh_quota(
                self.out_dir, force=False, which_fn=lambda _: "/fake/agy",
                runner=lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, stdout=_sample_agy_stdout(), stderr=b""),
                now_fn=lambda: clock["now"], timeout=20.0,
            )
        self.assertFalse(recovered2["throttled"])
        self.assertFalse(recovered2["stale"])
        self.assertNotIn("error", recovered2)
        self.assertEqual(recovered2["fetched_at"], 3113)

        # 5. Budget exhaustion skips retry when remaining budget < min_retry_timeout
        mono = {"t": 0.0}
        budget_calls = {"n": 0}

        def slow_exhaust_runner(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[bytes]:
            budget_calls["n"] += 1
            mono["t"] += 37.5
            return subprocess.CompletedProcess(cmd, 1, stdout=b"", stderr=b"Error: slow fail\n")

        with self.assertRaises(squota_parse.AgyCommandError):
            squota._run_agy_usage_with_retry(
                "/fake/agy",
                runner=slow_exhaust_runner,
                timeout=20.0,
                retry_delay_sec=0.0,
                monotonic_fn=lambda: mono["t"],
            )
        self.assertEqual(budget_calls["n"], 1)

        # 6. Real subprocess path serializes overlapping _run_command_with_process_group calls
        overlap = {"active": 0, "max_active": 0}
        entered = threading.Event()

        def fake_pg_run(cmd: list[str], _timeout: float) -> subprocess.CompletedProcess[bytes]:
            overlap["active"] += 1
            overlap["max_active"] = max(overlap["max_active"], overlap["active"])
            entered.set()
            time.sleep(0.05)
            overlap["active"] -= 1
            return subprocess.CompletedProcess(cmd, 0, stdout=_sample_agy_stdout(), stderr=b"")

        with mock.patch.object(squota_parse, "_run_command_with_process_group", side_effect=fake_pg_run):
            t1 = threading.Thread(target=lambda: squota_parse.run_agy_usage("/fake/agy", runner=subprocess.run))
            t2 = threading.Thread(target=lambda: squota_parse.run_agy_usage("/fake/agy", runner=subprocess.run))
            t1.start()
            entered.wait(timeout=1.0)
            t2.start()
            t1.join(timeout=2.0)
            t2.join(timeout=2.0)
        self.assertEqual(overlap["max_active"], 1)

        # 7. find_agy_executable caches default shutil.which lookup and invalidates on missing file / clear
        squota.clear_quota_state()
        fake_bin = self.out_dir / "fake_agy.exe"
        fake_bin.write_bytes(b"stub")
        which_calls = {"n": 0}

        def counting_which(_name: str) -> str | None:
            which_calls["n"] += 1
            return str(fake_bin) if fake_bin.is_file() else None

        with (
            mock.patch.object(squota_parse.shutil, "which", side_effect=counting_which),
            mock.patch.object(squota_parse.Path, "home", return_value=self.out_dir),
        ):
            self.assertEqual(squota_parse.find_agy_executable(which_fn=squota_parse.shutil.which), str(fake_bin))
            self.assertEqual(squota_parse.find_agy_executable(which_fn=squota_parse.shutil.which), str(fake_bin))
            self.assertEqual(which_calls["n"], 1)
            fake_bin.unlink()
            self.assertIsNone(squota_parse.find_agy_executable(which_fn=squota_parse.shutil.which))
            self.assertEqual(which_calls["n"], 2)
        squota.clear_quota_state()


class QuotaHttpEndpointTests(ServerPricingBase):
    def setUp(self) -> None:
        super().setUp()
        squota.clear_quota_state()

    def tearDown(self) -> None:
        squota.clear_quota_state()
        super().tearDown()

    def test_quota_http_routes_security_and_settings_collapse_pref(self) -> None:
        fake_payload = {
            "ok": True,
            "available": True,
            "status": "ok",
            "refreshing": False,
            "stale": False,
            "throttled": False,
            "fetched_at": 1798000000,
            "description": "quota desc",
            "groups": [],
        }

        # GET /api/quota security + no-store
        st_cs, _, _ = self._req("GET", "/api/quota", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(st_cs, 403)
        with mock.patch.object(squota, "get_quota_snapshot", return_value=fake_payload):
            st_g, hdrs_g, raw_g = self._req("GET", "/api/quota")
        self.assertEqual(st_g, 200)
        self.assertEqual(hdrs_g.get("cache-control"), "no-store")
        self.assertEqual(json.loads(raw_g.decode("utf-8"))["status"], "ok")

        # GET /api/quota/refresh -> 405 Allow: POST
        st_405, hdrs_405, _ = self._req("GET", "/api/quota/refresh")
        self.assertEqual(st_405, 405)
        self.assertEqual(hdrs_405.get("allow"), "POST")

        # POST /api/quota/refresh guards + query/body flags
        st_p403, _, _ = self._req("POST", "/api/quota/refresh", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(st_p403, 403)
        st_p415, _, _ = self._req("POST", "/api/quota/refresh", body=b"{}", headers={"Content-Type": "text/plain"})
        self.assertEqual(st_p415, 415)
        st_p400, _, _ = self._req("POST", "/api/quota/refresh", body=b"{bad", headers={"Content-Type": "application/json"})
        self.assertEqual(st_p400, 400)

        with mock.patch.object(squota, "refresh_quota", return_value={**fake_payload, "refreshing": True}) as m_ref:
            st_ok, hdrs_ok, raw_ok = self._req(
                "POST",
                "/api/quota/refresh?async=1",
                body=b'{"force": true}',
                headers={"Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"},
            )
        self.assertEqual(st_ok, 200)
        self.assertEqual(hdrs_ok.get("cache-control"), "no-store")
        self.assertTrue(json.loads(raw_ok.decode("utf-8"))["refreshing"])
        m_ref.assert_called_once_with(self.out_dir.resolve(), async_mode=True, force=True)

        # settings.py persists ui.quotaCollapsed boolean and strips non-bool
        saved = ssettings.save_settings(self.out_dir, {"ui": {"quotaCollapsed": True}})
        self.assertIs(saved["ui"]["quotaCollapsed"], True)
        saved2 = ssettings.save_settings(self.out_dir, {"ui": {"quotaCollapsed": "yes"}})
        self.assertIs(saved2["ui"]["quotaCollapsed"], True)
        saved3 = ssettings.save_settings(self.out_dir, {"ui": {"quotaCollapsed": False}})
        self.assertIs(saved3["ui"]["quotaCollapsed"], False)

        # Unexpected quota service failures return clean 500 JSON with no-store instead of dropping socket
        with mock.patch.object(squota, "get_quota_snapshot", side_effect=RuntimeError("boom-get")):
            st_g500, hdrs_g500, raw_g500 = self._req("GET", "/api/quota")
        self.assertEqual(st_g500, 500)
        self.assertEqual(hdrs_g500.get("cache-control"), "no-store")
        self.assertEqual(json.loads(raw_g500.decode("utf-8"))["ok"], False)

        with mock.patch.object(squota, "refresh_quota", side_effect=RuntimeError("boom-post")):
            st_p500, hdrs_p500, raw_p500 = self._req(
                "POST", "/api/quota/refresh", headers={"Sec-Fetch-Site": "same-origin"}
            )
        self.assertEqual(st_p500, 500)
        self.assertEqual(hdrs_p500.get("cache-control"), "no-store")
        self.assertEqual(json.loads(raw_p500.decode("utf-8"))["ok"], False)
