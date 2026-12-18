"""Thread-safe reader-writer lock and atomic isolated hot-reload manager for collector/*.py."""

from __future__ import annotations

import hashlib
import sys
import threading
import time
import types
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, NamedTuple

from server_core.cache import file_stat_sig, read_file_bytes_with_retry

COLLECTOR_SUBMODULE_ORDER = (
    "models",
    "proto",
    "sqlite_utils",
    "metadata",
    "discovery",
    "transcript_scan",
    "transcript",
    "native_db_decode",
    "native_db",
    "sources",
    "cache",
    "db_aggregate",
    "db",
    "outputs",
    "pipeline",
    "query_time",
    "query_common",
    "query_tools",
    "query_meta",
    "query_summaries",
    "query_timelines",
    "query_overview",
    "query_detail",
    "query_conversations",
    "query",
)


class ReadWriteLock:
    """Writer-preferring, writer-reentrant reader-writer lock protecting hot-reload module swaps."""

    def __init__(self) -> None:
        self._cond = threading.Condition(threading.Lock())
        self._readers = 0
        self._writers_waiting = 0
        self._writer_active = False
        self._writer_thread: int | None = None
        self._writer_depth = 0

    def acquire_read(self) -> None:
        tid = threading.get_ident()
        with self._cond:
            if self._writer_active and self._writer_thread == tid:
                return
            while self._writer_active or self._writers_waiting > 0:
                self._cond.wait()
            self._readers += 1

    def release_read(self) -> None:
        tid = threading.get_ident()
        with self._cond:
            if self._writer_active and self._writer_thread == tid:
                return
            self._readers -= 1
            if self._readers == 0:
                self._cond.notify_all()

    def acquire_write(self) -> None:
        tid = threading.get_ident()
        with self._cond:
            if self._writer_active and self._writer_thread == tid:
                self._writer_depth += 1
                return
            self._writers_waiting += 1
            try:
                while self._writer_active or self._readers > 0:
                    self._cond.wait()
                self._writer_active = True
                self._writer_thread = tid
                self._writer_depth = 1
            finally:
                self._writers_waiting -= 1

    def release_write(self) -> None:
        with self._cond:
            self._writer_depth -= 1
            if self._writer_depth == 0:
                self._writer_active = False
                self._writer_thread = None
                self._cond.notify_all()

    @contextmanager
    def read(self) -> Iterator[None]:
        self.acquire_read()
        try:
            yield
        finally:
            self.release_read()

    @contextmanager
    def write(self) -> Iterator[None]:
        self.acquire_write()
        try:
            yield
        finally:
            self.release_write()


MODULE_RWLOCK = ReadWriteLock()


class CompiledCollectBundle(NamedTuple):
    mod_name: str
    main_path: Path
    main_code: Any
    pkg_dir: Path
    compiled_submods: tuple[tuple[str, Path, Any], ...]


def collect_watch_sig(
    collect_path: Path,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[tuple[str, int, int], ...] | None:
    """Return combined (rel_name, mtime_ns, size) signature for collect.py + collector/*.py."""
    main_sig = file_stat_sig(collect_path, sleep_fn=sleep_fn)
    if main_sig is None:
        return None
    items: list[tuple[str, int, int]] = [(collect_path.name, main_sig[0], main_sig[1])]
    pkg_dir = collect_path.parent / "collector"
    if pkg_dir.is_dir():
        try:
            sub_files = sorted(pkg_dir.glob("*.py"), key=lambda p: p.name)
        except OSError:
            sub_files = []
        for sub in sub_files:
            sig = file_stat_sig(sub, sleep_fn=sleep_fn)
            if sig is not None:
                items.append((f"collector/{sub.name}", sig[0], sig[1]))
    return tuple(items)


def format_code_sig(stat_sig: tuple[tuple[str, int, int], ...] | None) -> str:
    """Return compact 12-hex-char fingerprint for the loaded collector code generation."""
    if stat_sig is None:
        return "init"
    return hashlib.sha256(repr(stat_sig).encode("utf-8")).hexdigest()[:12]


def compile_isolated_collect_sources(
    path: Path,
    sig: tuple[tuple[str, int, int], ...],
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> CompiledCollectBundle:
    """Read and compile collect.py + collector/*.py outside MODULE_RWLOCK."""
    sig_hash = hashlib.sha256(repr(sig).encode("utf-8")).hexdigest()[:16]
    mod_name = f"_collect_hot_{sig_hash}"

    main_source = read_file_bytes_with_retry(path, sleep_fn=sleep_fn).decode("utf-8")
    main_code = compile(main_source, str(path), "exec")

    pkg_dir = path.parent / "collector"
    compiled_submods: list[tuple[str, Path, Any]] = []
    if pkg_dir.is_dir():
        ordered_names: list[str] = [
            name for name in COLLECTOR_SUBMODULE_ORDER if (pkg_dir / f"{name}.py").is_file()
        ]
        for extra in sorted(pkg_dir.glob("*.py"), key=lambda p: p.name):
            if extra.stem != "__init__" and extra.stem not in ordered_names:
                ordered_names.append(extra.stem)

        for name in ordered_names:
            sub_path = pkg_dir / f"{name}.py"
            sub_src = read_file_bytes_with_retry(sub_path, sleep_fn=sleep_fn).decode("utf-8")
            compiled_submods.append((f"collector.{name}", sub_path, compile(sub_src, str(sub_path), "exec")))

        init_path = pkg_dir / "__init__.py"
        if init_path.is_file():
            init_src = read_file_bytes_with_retry(init_path, sleep_fn=sleep_fn).decode("utf-8")
            compiled_submods.append(("collector", init_path, compile(init_src, str(init_path), "exec")))

    return CompiledCollectBundle(
        mod_name=mod_name,
        main_path=path,
        main_code=main_code,
        pkg_dir=pkg_dir,
        compiled_submods=tuple(compiled_submods),
    )


def exec_compiled_collect_module(bundle: CompiledCollectBundle) -> Any:
    """Execute pre-compiled collect bundle atomically under MODULE_RWLOCK.write()."""
    with MODULE_RWLOCK.write():
        saved_pkg_mods: dict[str, Any] = {}
        if bundle.compiled_submods:
            saved_pkg_mods = {
                k: v for k, v in sys.modules.items() if k == "collector" or k.startswith("collector.")
            }
            for k in list(saved_pkg_mods.keys()):
                sys.modules.pop(k, None)

            pkg_shell = types.ModuleType("collector")
            pkg_shell.__file__ = str(bundle.pkg_dir / "__init__.py")
            pkg_shell.__package__ = "collector"
            pkg_shell.__path__ = [str(bundle.pkg_dir)]
            sys.modules["collector"] = pkg_shell

        module = types.ModuleType(bundle.mod_name)
        module.__file__ = str(bundle.main_path)
        module.__package__ = ""
        sys.modules[bundle.mod_name] = module
        try:
            for fqname, sub_path, code_obj in bundle.compiled_submods:
                if fqname == "collector":
                    target_mod = sys.modules["collector"]
                else:
                    target_mod = types.ModuleType(fqname)
                    target_mod.__file__ = str(sub_path)
                    target_mod.__package__ = "collector"
                    sys.modules[fqname] = target_mod
                exec(code_obj, target_mod.__dict__)
                if fqname != "collector":
                    setattr(sys.modules["collector"], fqname.split(".", 1)[1], target_mod)

            exec(bundle.main_code, module.__dict__)
            if not callable(getattr(module, "run_collect", None)):
                raise AttributeError("collect.py 缺少可调用的 run_collect 函数")
        except Exception:
            sys.modules.pop(bundle.mod_name, None)
            if bundle.compiled_submods:
                for k in list(sys.modules.keys()):
                    if k == "collector" or k.startswith("collector."):
                        sys.modules.pop(k, None)
                sys.modules.update(saved_pkg_mods)
            raise

        sys.modules.pop(bundle.mod_name, None)
        return module


def load_isolated_collect_module(
    path: Path,
    sig: tuple[tuple[str, int, int], ...],
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> Any:
    """Compile outside lock, then swap `sys.modules['collector*']` atomically under write lock."""
    bundle = compile_isolated_collect_sources(path, sig, sleep_fn=sleep_fn)
    return exec_compiled_collect_module(bundle)
