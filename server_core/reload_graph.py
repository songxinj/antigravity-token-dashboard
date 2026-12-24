"""Recursive file discovery, AST dependency extraction, and topological sort for `collector/**`."""

from __future__ import annotations

import ast
import heapq
from collections.abc import Iterator
from pathlib import Path
from typing import Any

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

_LEGACY_ORDER_INDEX: dict[str, int] = {name: i for i, name in enumerate(COLLECTOR_SUBMODULE_ORDER)}


def iter_collector_py_files(pkg_dir: Path) -> list[Path]:
    """Recursively list `collector/**/*.py` excluding `__pycache__` and hidden paths."""
    if not pkg_dir.is_dir():
        return []
    try:
        candidates = list(pkg_dir.rglob("*.py"))
    except OSError:
        return []
    valid: list[tuple[str, Path]] = []
    for path in candidates:
        rel_parts = path.relative_to(pkg_dir).parts
        if any(part == "__pycache__" or part.startswith(".") for part in rel_parts):
            continue
        valid.append(("/".join(rel_parts), path))
    valid.sort(key=lambda item: item[0])
    return [item[1] for item in valid]


def module_fqname(pkg_dir: Path, py_path: Path) -> tuple[str, bool]:
    rel_parts = list(py_path.relative_to(pkg_dir).parts)
    if py_path.stem == "__init__":
        return ".".join(["collector", *rel_parts[:-1]]), True
    return ".".join(["collector", *rel_parts[:-1], py_path.stem]), False


def _is_type_checking_guard(test: ast.expr) -> bool:
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    if isinstance(test, ast.Attribute):
        return test.attr == "TYPE_CHECKING"
    return False


def _iter_runtime_import_nodes(node: ast.AST) -> Iterator[ast.Import | ast.ImportFrom]:
    """Yield module-level imports executed during `exec()`, skipping defs and TYPE_CHECKING."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if isinstance(child, ast.If) and _is_type_checking_guard(child.test):
            for orelse_stmt in child.orelse:
                yield from _iter_runtime_import_nodes(orelse_stmt)
            continue
        if isinstance(child, (ast.Import, ast.ImportFrom)):
            yield child
        else:
            yield from _iter_runtime_import_nodes(child)


def _resolve_import_from_base(base_pkg: str, node: ast.ImportFrom) -> str:
    if node.level == 0:
        return node.module or ""
    pkg_parts = base_pkg.split(".")
    keep = len(pkg_parts) - (node.level - 1)
    if keep < 1:
        return ""
    prefix = ".".join(pkg_parts[:keep])
    return f"{prefix}.{node.module}" if node.module else prefix


def _collect_from_import_targets(
    fqname: str,
    target_base: str,
    names: list[ast.alias],
    all_fqnames: set[str],
    deps: set[str],
) -> None:
    for alias in names:
        cand = f"{target_base}.{alias.name}"
        if alias.name != "*" and cand in all_fqnames and cand != fqname:
            deps.add(cand)
        elif target_base in all_fqnames and target_base != fqname:
            deps.add(target_base)


def extract_collector_deps(
    fqname: str,
    is_pkg: bool,
    tree: ast.Module,
    all_fqnames: set[str],
) -> set[str]:
    base_pkg = fqname if is_pkg else fqname.rsplit(".", 1)[0]
    deps: set[str] = set()
    for imp in _iter_runtime_import_nodes(tree):
        if isinstance(imp, ast.Import):
            deps.update(a.name for a in imp.names if a.name in all_fqnames and a.name != fqname)
            continue
        target_base = _resolve_import_from_base(base_pkg, imp)
        if target_base == "collector" or target_base.startswith("collector."):
            _collect_from_import_targets(fqname, target_base, imp.names, all_fqnames, deps)
    return deps


def _module_sort_key(fqname: str, is_pkg: bool) -> tuple[int, int, int, str]:
    if fqname == "collector":
        return (4, 9999, 0, fqname)
    parts = fqname.split(".")
    if len(parts) == 2 and not is_pkg:
        short = parts[1]
        if short in _LEGACY_ORDER_INDEX:
            return (2, _LEGACY_ORDER_INDEX[short], 1, fqname)
        return (3, 9999, 1, fqname)
    tier = 1 if is_pkg else 0
    return (tier, 0, -len(parts), fqname)


def toposort_collector_modules(
    entries: dict[str, tuple[bool, Path, Any, set[str]]],
) -> list[tuple[str, Path, Any]]:
    in_degree: dict[str, int] = {fq: len(info[3]) for fq, info in entries.items()}
    dependents: dict[str, list[str]] = {fq: [] for fq in entries}
    for fq, (_, _, _, deps) in entries.items():
        for dep in deps:
            dependents[dep].append(fq)

    heap: list[tuple[tuple[int, int, int, str], str]] = [
        (_module_sort_key(fq, info[0]), fq) for fq, info in entries.items() if in_degree[fq] == 0
    ]
    heapq.heapify(heap)

    ordered: list[tuple[str, Path, Any]] = []
    visited: set[str] = set()
    while heap:
        _, fq = heapq.heappop(heap)
        if fq in visited:
            continue
        visited.add(fq)
        _, path, code_obj, _ = entries[fq]
        ordered.append((fq, path, code_obj))
        for child in dependents[fq]:
            in_degree[child] -= 1
            if in_degree[child] == 0:
                heapq.heappush(heap, (_module_sort_key(child, entries[child][0]), child))

    if len(ordered) < len(entries):
        rem = sorted((fq for fq in entries if fq not in visited), key=lambda fq: _module_sort_key(fq, entries[fq][0]))
        ordered.extend((fq, entries[fq][1], entries[fq][2]) for fq in rem)
    return ordered


def collect_package_dirs(pkg_dir: Path, py_files: list[Path]) -> tuple[tuple[str, Path], ...]:
    pkg_map: dict[str, Path] = {"collector": pkg_dir}
    for sub in py_files:
        rel_parts = sub.relative_to(pkg_dir).parts[:-1]
        cur_dir = pkg_dir
        cur_fq = "collector"
        for part in rel_parts:
            cur_dir = cur_dir / part
            cur_fq = f"{cur_fq}.{part}"
            pkg_map[cur_fq] = cur_dir
    return tuple(sorted(pkg_map.items(), key=lambda item: (item[0].count("."), item[0])))
