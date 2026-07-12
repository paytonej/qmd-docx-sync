"""Low-level helpers for shelling out to pandoc and walking its JSON AST.

We deliberately avoid pypandoc (not installed everywhere) and just call
pandoc directly with subprocess. Only pandoc >= 2.0 is required (needs
--track-changes support).

Many users have Quarto installed but no *standalone* pandoc on PATH —
Quarto bundles its own pandoc internally and doesn't expose it as a
system-wide `pandoc` command. If a bare `pandoc` binary isn't found, we
try two fallbacks, in order:

1. Look for a working pandoc binary inside the Quarto installation tree
   itself (near wherever the `quarto` executable actually lives, after
   resolving symlinks/shims). If found and verified runnable, its path is
   cached and used directly for full speed.
2. Failing that, fall back to Quarto's own documented `quarto pandoc`
   passthrough command (see https://quarto.org/docs/cli/pandoc.html),
   which is guaranteed to work regardless of how/where Quarto vendored
   its pandoc copy, at the cost of Quarto's CLI startup overhead on every
   call.

Note we intentionally do *not* rely on `quarto run <script>` to "leak"
pandoc onto PATH for a child script — in practice it does not do this;
only `quarto pandoc` and `quarto render` are guaranteed to find Quarto's
bundled pandoc.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional


class PandocNotFoundError(RuntimeError):
    pass


_resolved_cmd: Optional[list[str]] = None
_resolution_attempted = False
_api_version: Optional[list] = None

_PANDOC_NAMES = ("pandoc.exe", "pandoc") if os.name == "nt" else ("pandoc",)


def _verify_pandoc_binary(path: str) -> bool:
    try:
        proc = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=15)
        return proc.returncode == 0 and "pandoc" in proc.stdout.lower()
    except Exception:
        return False


def _candidate_roots(quarto_exe: str) -> list[Path]:
    """Directories to search for a bundled pandoc, ordered closest-first:
    the quarto executable's own directory and a few ancestors, covering
    layouts like <root>/bin/quarto, <prefix>/bin/quarto with resources
    under <prefix>/share/quarto/..., etc. Resolves symlinks (Homebrew,
    conda, and version managers all shim `quarto` through one or more
    symlinks) so we search the real installation, not the shim location.
    """
    try:
        real = Path(quarto_exe).resolve(strict=True)
    except OSError:
        return []
    # Keep this narrow: only the executable's own directory and its
    # immediate parent (covers the overwhelmingly common <prefix>/bin/quarto
    # layout, rooted at <prefix>). Walking further up risks landing on a
    # broad, slow-to-search directory (e.g. an entire conda env or Homebrew
    # Cellar) and picking up an unrelated binary. If this doesn't find
    # anything, the `quarto pandoc` passthrough is the correctness-guaranteed
    # fallback.
    roots = [real.parent]
    if real.parent.parent != real.parent:
        roots.append(real.parent.parent)
    return roots


def _search_for_bundled_pandoc(quarto_exe: str) -> Optional[str]:
    for root in _candidate_roots(quarto_exe):
        if not root.exists():
            continue
        try:
            found = []
            for name in _PANDOC_NAMES:
                found.extend(p for p in root.rglob(name) if p.is_file())
        except (OSError, PermissionError):
            continue
        # Prefer paths that look like Quarto's vendored-tools location.
        found.sort(key=lambda p: ("tools" not in p.parts, len(p.parts)))
        for candidate in found:
            if os.access(candidate, os.X_OK) and _verify_pandoc_binary(str(candidate)):
                return str(candidate)
    return None


def _quarto_pandoc_passthrough_works() -> bool:
    try:
        proc = subprocess.run(
            ["quarto", "pandoc", "--version"], capture_output=True, text=True, timeout=30
        )
        return proc.returncode == 0 and "pandoc" in proc.stdout.lower()
    except Exception:
        return False


def _resolve_api_version(pandoc_cmd: list[str]) -> list:
    """Ask this specific pandoc build what pandoc-api-version it expects,
    by round-tripping a trivial document, instead of hardcoding a value.
    pandoc-types (and therefore the expected API version, and even the
    Table AST shape) has changed across pandoc releases, so a hardcoded
    version breaks against other pandoc installs. Cached after first call.
    """
    global _api_version
    if _api_version is not None:
        return _api_version
    try:
        proc = subprocess.run(
            pandoc_cmd + ["-f", "markdown", "-t", "json"],
            input="",
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode == 0:
            data = json.loads(proc.stdout)
            v = data.get("pandoc-api-version")
            if isinstance(v, list) and v:
                _api_version = v
                return v
    except Exception:
        pass
    # Fall back to a reasonably modern guess rather than crashing outright;
    # if this is wrong pandoc will raise a clear "Incompatible API
    # versions" error rather than silently misbehaving.
    _api_version = [1, 23]
    return _api_version


def check_pandoc() -> list[str]:
    """Resolve a working pandoc invocation, trying (in order): a
    standalone `pandoc` on PATH, a pandoc binary found inside the Quarto
    installation tree, and Quarto's `quarto pandoc` passthrough command.
    Returns the resolved command as a list (usually a single-element path,
    but `["quarto", "pandoc"]` in the passthrough case) to prefix onto
    pandoc's arguments. Result is cached for the life of the process.
    """
    global _resolved_cmd, _resolution_attempted
    if _resolution_attempted:
        if _resolved_cmd is None:
            raise PandocNotFoundError(_not_found_message())
        return _resolved_cmd

    _resolution_attempted = True

    direct = shutil.which("pandoc")
    if direct:
        _resolved_cmd = [direct]
        return _resolved_cmd

    quarto = shutil.which("quarto")
    if quarto:
        bundled = _search_for_bundled_pandoc(quarto)
        if bundled:
            _resolved_cmd = [bundled]
            return _resolved_cmd

        if _quarto_pandoc_passthrough_works():
            _resolved_cmd = ["quarto", "pandoc"]
            return _resolved_cmd

    raise PandocNotFoundError(_not_found_message())


def _not_found_message() -> str:
    if shutil.which("quarto"):
        return (
            "Could not find a working pandoc. `quarto` is on PATH, but no "
            "pandoc binary was found inside the Quarto install, and "
            "`quarto pandoc --version` did not run successfully either. "
            "Try running `quarto pandoc --version` yourself to see the "
            "underlying error, or install standalone pandoc from "
            "https://pandoc.org/installing.html."
        )
    return (
        "pandoc was not found on PATH, and no `quarto` executable was found "
        "either (Quarto bundles its own pandoc, which this tool can use as a "
        "fallback). Install standalone pandoc from "
        "https://pandoc.org/installing.html, or make sure `quarto` is on PATH."
    )


def docx_to_ast(docx_path: Path, media_dir: Path) -> dict[str, Any]:
    """Convert a docx to pandoc's native JSON AST, resolving all track
    changes into insertion/deletion/comment-start/comment-end spans, and
    extracting embedded media (images) to media_dir.
    """
    pandoc_cmd = check_pandoc()
    media_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        pandoc_cmd
        + [
            str(docx_path),
            "--track-changes=all",
            "-t",
            "json",
            f"--extract-media={media_dir}",
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"pandoc failed to read {docx_path}:\n{proc.stderr}")
    return json.loads(proc.stdout)


def inlines_to_markdown(inlines: list[dict]) -> str:
    """Render a list of pandoc Inline nodes back to markdown text by
    wrapping them in a minimal Pandoc document and asking pandoc's markdown
    writer to render it. This is far more reliable than hand-formatting
    bold/italic/links ourselves.
    """
    pandoc_cmd = check_pandoc()
    if not inlines:
        return ""
    doc = {
        "pandoc-api-version": _resolve_api_version(pandoc_cmd),
        "meta": {},
        "blocks": [{"t": "Plain", "c": inlines}],
    }
    proc = subprocess.run(
        pandoc_cmd + ["-f", "json", "-t", "markdown", "--wrap=none"],
        input=json.dumps(doc),
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"pandoc failed to render inlines to markdown:\n{proc.stderr}")
    return proc.stdout.strip("\n")


def markdown_to_plain(text: str) -> str:
    """Normalize a chunk of (quarto-flavoured) markdown to plain text for
    fuzzy comparison purposes. Best-effort: quarto-only syntax (shortcodes,
    cross-refs, citations) will not resolve the way it would in a real
    render, callers should treat those blocks as low-confidence separately.
    """
    pandoc_cmd = check_pandoc()
    proc = subprocess.run(
        pandoc_cmd + ["-f", "markdown", "-t", "plain", "--wrap=none"],
        input=text,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        # Fall back to a crude strip if pandoc chokes on something unusual.
        return text
    return proc.stdout.strip()


def table_grid_cells(block: dict) -> list[list[list[dict]]]:
    """Return a table's cells as a grid: list of rows, each row a list of
    cells, each cell a list of pandoc Block. Handles both the legacy
    pandoc-types <1.22 Table shape (pandoc < 2.10, 5-element `c`:
    [caption, aligns, widths, headerRow, bodyRows], cell = [Block]) and the
    modern >=1.22 shape (pandoc >= 2.10, 6-element `c`:
    [Attr, Caption, [ColSpec], TableHead, [TableBody], TableFoot], cell =
    [Attr, Alignment, RowSpan, ColSpan, [Block]]). Row/colspan is ignored
    (cells are taken in document order at their starting position) since
    only simple, unspanned tables are supported for patching anyway.
    """
    c = block["c"]
    if len(c) == 5:
        header_row, body_rows = c[3], c[4]
        return [header_row] + list(body_rows)

    # modern shape
    _, _, _, table_head, table_bodies, table_foot = c

    def rows_from(section_rows):
        out = []
        for row in section_rows:
            # row = [Attr, [Cell, ...]]; Cell = [Attr, Alignment, RowSpan, ColSpan, [Block]]
            out.append([cell[4] for cell in row[1]])
        return out

    grid: list[list[list[dict]]] = []
    grid.extend(rows_from(table_head[1]))
    for tbody in table_bodies:
        # tbody = [Attr, RowHeadColumns, [intermediate head Row], [body Row]]
        grid.extend(rows_from(tbody[2]))
        grid.extend(rows_from(tbody[3]))
    grid.extend(rows_from(table_foot[1]))
    return grid


def walk_blocks(blocks: list[dict]):
    """Yield (block, ancestry) recursively for every block in a pandoc AST,
    descending into containers (BlockQuote, Div, list items, table cells).
    """
    for b in blocks:
        yield b
        t = b.get("t")
        c = b.get("c")
        if t in ("BlockQuote", "Div"):
            inner = c[1] if t == "Div" else c
            yield from walk_blocks(inner)
        elif t in ("BulletList", "OrderedList"):
            items = c if t == "BulletList" else c[1]
            for item in items:
                yield from walk_blocks(item)
        elif t == "Table":
            for row in table_grid_cells(b):
                for cell_blocks in row:
                    yield from walk_blocks(cell_blocks)
