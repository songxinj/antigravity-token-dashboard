"""Zero-dependency declarative HTML template assembler for Antigravity Token Dashboard.

Composes `templates/shell.html` and `<!-- @include partials/*.html -->` fragments into
the complete dashboard HTML. Used live by `server_core.bundle` (with mtime caching) and
via CLI (`python -m server_core.html_assembler`) to materialize the offline `index.html`.
"""

from __future__ import annotations

import re
import sys
import time
from collections.abc import Callable
from pathlib import Path

from server_core.cache import read_file_bytes_and_stat_with_retry

TEMPLATES_DIRNAME = "templates"
SHELL_REL_PATH = "templates/shell.html"
_INCLUDE_RE = re.compile(r"^([ \t]*)<!--\s*@include\s+([A-Za-z0-9_./-]+)\s*-->[ \t]*\r?$")
_GENERATED_BANNER = "<!-- Generated from templates/shell.html & templates/partials/*.html; run `python -m server_core.html_assembler` after editing templates. -->\n"


def _resolve_template_path(templates_root: Path, rel_inc: str) -> Path:
    if not rel_inc or rel_inc.startswith("/") or "\\" in rel_inc or ".." in rel_inc.split("/"):
        raise ValueError(f"非法的模板包含路径: {rel_inc}")
    target = (templates_root / rel_inc).resolve()
    if not target.is_relative_to(templates_root) or not target.is_file():
        raise FileNotFoundError(f"模板片段不存在: {rel_inc}")
    return target


def _indent_block(text: str, prefix: str) -> str:
    if not prefix:
        return text
    out_lines = [(prefix + line if line else "") for line in text.splitlines()]
    return "\n".join(out_lines)


def _expand_template(
    file_path: Path,
    *,
    base_dir: Path,
    templates_root: Path,
    visited_stack: set[Path],
    used_stats: list[tuple[str, int, int]],
    used_set: set[str],
    sleep_fn: Callable[[float], None],
) -> str:
    resolved = file_path.resolve()
    if resolved in visited_stack:
        raise ValueError(f"检测到模板循环包含: {resolved.name}")
    visited_stack.add(resolved)
    try:
        rel_str = resolved.relative_to(base_dir).as_posix()
        raw_bytes, mtime_ns, size = read_file_bytes_and_stat_with_retry(resolved, sleep_fn=sleep_fn)
        if rel_str not in used_set:
            used_set.add(rel_str)
            used_stats.append((rel_str, mtime_ns, size))

        raw = raw_bytes.decode("utf-8").replace("\r\n", "\n")
        out_lines: list[str] = []
        for line in raw.splitlines():
            match = _INCLUDE_RE.match(line)
            if not match:
                out_lines.append(line)
                continue
            indent, inc_rel = match.group(1), match.group(2)
            inc_path = _resolve_template_path(templates_root, inc_rel)
            expanded = _expand_template(
                inc_path,
                base_dir=base_dir,
                templates_root=templates_root,
                visited_stack=visited_stack,
                used_stats=used_stats,
                used_set=used_set,
                sleep_fn=sleep_fn,
            ).rstrip("\n")
            out_lines.append(_indent_block(expanded, indent))
        return "\n".join(out_lines) + "\n"
    finally:
        visited_stack.discard(resolved)


def has_modular_templates(base_dir: Path) -> bool:
    """Return True if `templates/shell.html` exists under `base_dir`."""
    return (base_dir.resolve() / SHELL_REL_PATH).is_file()


def assemble_html_with_stats(
    base_dir: Path,
    *,
    include_banner: bool = True,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[str, tuple[tuple[str, int, int], ...]]:
    """Assemble full HTML text and atomic `(rel_path, mtime_ns, size)` tuples from open fds."""
    root = base_dir.resolve()
    templates_root = (root / TEMPLATES_DIRNAME).resolve()
    shell_path = (root / SHELL_REL_PATH).resolve()
    if not shell_path.is_file():
        raise FileNotFoundError(f"缺少主模板文件: {SHELL_REL_PATH}")

    used_stats: list[tuple[str, int, int]] = []
    html = _expand_template(
        shell_path,
        base_dir=root,
        templates_root=templates_root,
        visited_stack=set(),
        used_stats=used_stats,
        used_set=set(),
        sleep_fn=sleep_fn,
    )
    if include_banner and html.startswith("<!DOCTYPE html>\n"):
        html = "<!DOCTYPE html>\n" + _GENERATED_BANNER + html[len("<!DOCTYPE html>\n") :]
    return html, tuple(used_stats)


def assemble_html(
    base_dir: Path,
    *,
    include_banner: bool = True,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[str, tuple[str, ...]]:
    """Assemble full HTML text from `templates/shell.html` and return `(html_text, source_rel_paths)`."""
    html, used_stats = assemble_html_with_stats(base_dir, include_banner=include_banner, sleep_fn=sleep_fn)
    return html, tuple(rel for rel, _, _ in used_stats)


def write_index_html(base_dir: Path) -> tuple[Path, tuple[str, ...]]:
    """Assemble `templates/` and write UTF-8 (no BOM, LF) `index.html` for offline `file://` parity."""
    root = base_dir.resolve()
    html, used_rels = assemble_html(root, include_banner=True)
    target = root / "index.html"
    target.write_text(html, encoding="utf-8", newline="\n")
    return target, used_rels


def is_index_html_in_sync(base_dir: Path) -> bool:
    """Return True iff on-disk `index.html` matches the assembled output from `templates/`."""
    root = base_dir.resolve()
    index_path = root / "index.html"
    if not index_path.is_file() or not has_modular_templates(root):
        return False
    expected, _ = assemble_html(root, include_banner=True)
    actual = index_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    return actual == expected


def main(argv: list[str] | None = None) -> int:
    _ = argv
    base_dir = Path(__file__).resolve().parent.parent
    out_path, used = write_index_html(base_dir)
    print(f"Assembled {out_path.name} from {len(used)} template files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
