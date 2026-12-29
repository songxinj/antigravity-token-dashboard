"""Thread-safe reader-writer lock and atomic isolated hot-reload manager for `collector/**`."""

from __future__ import annotations

import ast
import hashlib
import sys
import threading
import time
import types
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, NamedTuple

from server_core.cache import file_stat_sig, read_file_bytes_and_stat_with_retry
from server_core.reload_graph import (  # noqa: F401
    COLLECTOR_SUBMODULE_ORDER,
    collect_package_dirs,
    extract_collector_deps,
    iter_collector_py_files,
    module_fqname,
    toposort_collector_modules,
)


class ReadWriteLock:
    """Writer-preferring, reader- & writer-reentrant lock protecting hot-reload module swaps."""

    def __init__(self) -> None:
        self._cond = threading.Condition(threading.Lock())
        self._readers = 0
        self._reader_threads: dict[int, int] = {}
        self._writers_waiting = 0
        self._writer_active = False
        self._writer_thread: int | None = None
        self._writer_depth = 0

    def acquire_read(self) -> None:
        tid = threading.get_ident()
        with self._cond:
            if self._writer_active and self._writer_thread == tid:
                return
            cur_depth = self._reader_threads.get(tid, 0)
            if cur_depth > 0:
                self._reader_threads[tid] = cur_depth + 1
                self._readers += 1
                return
            while self._writer_active or self._writers_waiting > 0:
                self._cond.wait()
            self._reader_threads[tid] = 1
            self._readers += 1

    def release_read(self) -> None:
        tid = threading.get_ident()
        with self._cond:
            if self._writer_active and self._writer_thread == tid:
                return
            cur_depth = self._reader_threads.get(tid, 0)
            if cur_depth <= 0:
                raise RuntimeError("release_read called by thread without holding read lock")
            if cur_depth == 1:
                self._reader_threads.pop(tid, None)
            else:
                self._reader_threads[tid] = cur_depth - 1
            self._readers -= 1
            if self._readers == 0:
                self._cond.notify_all()

    def acquire_write(self) -> None:
        tid = threading.get_ident()
        with self._cond:
            if self._writer_active and self._writer_thread == tid:
                self._writer_depth += 1
                return
            if self._reader_threads.get(tid, 0) > 0:
                raise RuntimeError("Cannot upgrade read lock to write lock on the same thread")
            self._writers_waiting += 1
            try:
                while self._writer_active or self._readers > 0:
                    self._cond.wait()
                self._writer_active = True
                self._writer_thread = tid
                self._writer_depth = 1
            finally:
                self._writers_waiting -= 1
                if self._writers_waiting == 0 and not self._writer_active:
                    self._cond.notify_all()

    def release_write(self) -> None:
        tid = threading.get_ident()
        with self._cond:
            if not self._writer_active or self._writer_thread != tid or self._writer_depth <= 0:
                raise RuntimeError("release_write called by thread without holding write lock")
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
_ACTIVE_HOT_MOD_NAME: str | None = None


class CompiledCollectBundle(NamedTuple):
    mod_name: str
    main_path: Path
    main_code: Any
    pkg_dir: Path
    compiled_submods: tuple[tuple[str, Path, Any], ...]
    pkg_dirs: tuple[tuple[str, Path], ...] = ()
    actual_sig: tuple[tuple[str, int, int], ...] = ()


def collect_watch_sig(
    collect_path: Path,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[tuple[str, int, int], ...] | None:
    """Return combined `(rel_name, mtime_ns, size)` signature for `collect.py` + `collector/**/*.py`."""
    main_sig = file_stat_sig(collect_path, sleep_fn=sleep_fn)
    if main_sig is None:
        return None
    items: list[tuple[str, int, int]] = [(collect_path.name, main_sig[0], main_sig[1])]
    pkg_dir = collect_path.parent / "collector"
    for sub in iter_collector_py_files(pkg_dir):
        sig = file_stat_sig(sub, sleep_fn=sleep_fn)
        if sig is not None:
            rel_posix = sub.relative_to(pkg_dir).as_posix()
            items.append((f"collector/{rel_posix}", sig[0], sig[1]))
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
    """Read, AST-analyze, and compile `collect.py` + `collector/**/*.py` atomically outside `MODULE_RWLOCK`."""
    main_raw, main_mtime, main_size = read_file_bytes_and_stat_with_retry(path, sleep_fn=sleep_fn)
    main_code = compile(main_raw.decode("utf-8"), str(path), "exec")
    sig_items: list[tuple[str, int, int]] = [(path.name, main_mtime, main_size)]

    pkg_dir = path.parent / "collector"
    py_files = iter_collector_py_files(pkg_dir)
    if not py_files:
        actual_sig = tuple(sig_items)
        sig_hash = hashlib.sha256(repr(actual_sig).encode("utf-8")).hexdigest()[:16]
        return CompiledCollectBundle(f"_collect_hot_{sig_hash}", path, main_code, pkg_dir, (), (), actual_sig)

    parsed_raw: dict[str, tuple[bool, Path, ast.Module, Any]] = {}
    for sub_path in py_files:
        fqname, is_pkg = module_fqname(pkg_dir, sub_path)
        sub_raw, sub_mtime, sub_size = read_file_bytes_and_stat_with_retry(sub_path, sleep_fn=sleep_fn)
        rel_posix = sub_path.relative_to(pkg_dir).as_posix()
        sig_items.append((f"collector/{rel_posix}", sub_mtime, sub_size))
        tree = ast.parse(sub_raw.decode("utf-8"), filename=str(sub_path))
        code_obj = compile(tree, str(sub_path), "exec")
        parsed_raw[fqname] = (is_pkg, sub_path, tree, code_obj)

    actual_sig = tuple(sig_items)
    sig_hash = hashlib.sha256(repr(actual_sig).encode("utf-8")).hexdigest()[:16]
    mod_name = f"_collect_hot_{sig_hash}"
    all_fqnames = set(parsed_raw.keys())
    entries: dict[str, tuple[bool, Path, Any, set[str]]] = {
        fq: (is_pkg, sub_path, code_obj, extract_collector_deps(fq, is_pkg, tree, all_fqnames))
        for fq, (is_pkg, sub_path, tree, code_obj) in parsed_raw.items()
    }
    ordered_submods = tuple(toposort_collector_modules(entries))
    pkg_dirs = collect_package_dirs(pkg_dir, py_files)
    return CompiledCollectBundle(mod_name, path, main_code, pkg_dir, ordered_submods, pkg_dirs, actual_sig)


def _register_package_shells(bundle: CompiledCollectBundle) -> set[str]:
    pkg_entries = bundle.pkg_dirs or (("collector", bundle.pkg_dir),)
    pkg_names: set[str] = set()
    for pkg_fq, dir_path in pkg_entries:
        pkg_names.add(pkg_fq)
        shell = types.ModuleType(pkg_fq)
        shell.__file__ = str(dir_path / "__init__.py")
        shell.__package__ = pkg_fq
        shell.__path__ = [str(dir_path)]
        sys.modules[pkg_fq] = shell
        if "." in pkg_fq:
            parent_fq, attr_name = pkg_fq.rsplit(".", 1)
            parent_mod = sys.modules.get(parent_fq)
            if parent_mod is not None:
                setattr(parent_mod, attr_name, shell)
    return pkg_names


def _exec_submodules_in_order(bundle: CompiledCollectBundle, pkg_names: set[str]) -> None:
    for fqname, sub_path, code_obj in bundle.compiled_submods:
        if fqname in pkg_names:
            target_mod = sys.modules[fqname]
            target_mod.__file__ = str(sub_path)
        else:
            parent_fq = fqname.rsplit(".", 1)[0]
            target_mod = types.ModuleType(fqname)
            target_mod.__file__ = str(sub_path)
            target_mod.__package__ = parent_fq
            sys.modules[fqname] = target_mod
        exec(code_obj, target_mod.__dict__)
        if "." in fqname:
            parent_fq, attr_name = fqname.rsplit(".", 1)
            parent_mod = sys.modules.get(parent_fq)
            if parent_mod is not None:
                setattr(parent_mod, attr_name, target_mod)


def _rollback_collector_modules(mod_name: str, saved_pkg_mods: dict[str, Any], had_submods: bool) -> None:
    sys.modules.pop(mod_name, None)
    if had_submods:
        for key in list(sys.modules.keys()):
            if key == "collector" or key.startswith("collector."):
                sys.modules.pop(key, None)
        sys.modules.update(saved_pkg_mods)


def exec_compiled_collect_module(bundle: CompiledCollectBundle) -> Any:
    """Execute pre-compiled collect bundle atomically under `MODULE_RWLOCK.write()`."""
    global _ACTIVE_HOT_MOD_NAME
    with MODULE_RWLOCK.write():
        had_submods = bool(bundle.compiled_submods)
        saved_pkg_mods: dict[str, Any] = {}
        pkg_names: set[str] = set()
        if had_submods:
            saved_pkg_mods = {
                k: v for k, v in sys.modules.items() if k == "collector" or k.startswith("collector.")
            }
            for key in list(saved_pkg_mods.keys()):
                sys.modules.pop(key, None)
            pkg_names = _register_package_shells(bundle)

        module = types.ModuleType(bundle.mod_name)
        module.__file__ = str(bundle.main_path)
        module.__package__ = ""
        sys.modules[bundle.mod_name] = module
        try:
            _exec_submodules_in_order(bundle, pkg_names)
            exec(bundle.main_code, module.__dict__)
            if not callable(getattr(module, "run_collect", None)):
                raise AttributeError("collect.py 缺少可调用的 run_collect 函数")
        except BaseException:
            _rollback_collector_modules(bundle.mod_name, saved_pkg_mods, had_submods)
            raise

        prev_hot = _ACTIVE_HOT_MOD_NAME
        if prev_hot and prev_hot != bundle.mod_name:
            sys.modules.pop(prev_hot, None)
        _ACTIVE_HOT_MOD_NAME = bundle.mod_name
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
