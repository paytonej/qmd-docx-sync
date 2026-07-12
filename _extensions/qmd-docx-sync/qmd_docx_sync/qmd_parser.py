"""A pragmatic, line-based block splitter for .qmd files.

This is *not* a full CommonMark/Pandoc markdown parser. It only needs to
do one job well: split the source into an ordered list of blocks while
preserving exact source text and line ranges, so that later stages can
patch individual blocks back in place without disturbing anything else
(YAML front matter, code chunks, div fences, existing comments, etc).

Blocks with kind in PROSE_KINDS ("heading", "para", "list_item") are
candidates for automatic alignment/patching against the docx content.
Everything else (yaml, code_chunk, div fence markers, html_comment, table
— tables are matched separately) is treated as opaque and passed through
untouched. Div fences (":::") are *not* fully opaque: only the fence
lines themselves are opaque, their contents are parsed recursively so
that prose inside callouts/panels is still matchable (Word flattens divs
away entirely, so without this, unedited callout text would look "new"
during alignment and get duplicated).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from .pandoc_ast import markdown_to_plain

PROSE_KINDS = {"heading", "para", "list_item"}

_FENCE_RE = re.compile(r"^(\s*)(`{3,}|~{3,})(.*)$")
_DIV_FENCE_RE = re.compile(r"^(:{3,})(.*)$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_LIST_ITEM_RE = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$")
_HTML_COMMENT_START_RE = re.compile(r"^\s*<!--")
_DYNAMIC_PATTERNS = [
    re.compile(r"`\{[a-zA-Z]"),  # `{python} expr`  or  `{r} expr`
    re.compile(r"`r[ #]"),  # `r expr`  (knitr/R inline eval)
    re.compile(r"\{\{<"),  # {{< shortcode >}}
    re.compile(r"\[@[\w:-]"),  # [@citekey]
    re.compile(r"(?<!\w)@(fig|tbl|sec|eq|lst|thm|lem|cor|exm|def)-[\w-]+"),  # cross-refs
]
_SYNTAX_SENSITIVE_PATTERNS = [
    re.compile(r"\{#[\w-]"),  # {#custom-id}
    re.compile(r"\{\.[\w-]"),  # {.class}
    re.compile(r"\[\^[\w-]+\]"),  # [^footnote]
    re.compile(r"\$\$?[^$]+\$\$?"),  # inline/display math
    re.compile(r"^\s*<[a-zA-Z]"),  # raw HTML block
]


@dataclass
class Block:
    kind: str
    start_line: int  # inclusive, 0-indexed
    end_line: int  # exclusive
    raw_lines: list[str]
    level: Optional[int] = None  # heading level
    dynamic: bool = False
    syntax_sensitive: bool = False
    plain_text: str = ""
    cells: Optional[list[list[str]]] = None  # for kind == "table"
    marker: str = ""  # list item marker + indent, e.g. "- "

    @property
    def raw_text(self) -> str:
        return "".join(self.raw_lines)

    @property
    def matchable(self) -> bool:
        return self.kind in PROSE_KINDS


def _classify_prose(text: str) -> tuple[bool, bool]:
    dynamic = any(p.search(text) for p in _DYNAMIC_PATTERNS)
    syntax_sensitive = any(p.search(text) for p in _SYNTAX_SENSITIVE_PATTERNS)
    return dynamic, syntax_sensitive


def _split_table_row(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    cells = re.split(r"(?<!\\)\|", line)
    return [c.strip() for c in cells]


def _parse_range(lines: list[str], i: int, n: int) -> list[Block]:
    """Parse blocks in lines[i:n], recursing into div fences."""
    blocks: list[Block] = []

    while i < n:
        line = lines[i]
        stripped = line.rstrip("\n")

        if stripped.strip() == "":
            # Preserve blank-line gaps between blocks exactly (including
            # runs of more than one) as their own pass-through blocks —
            # otherwise reassembly in patch.py would concatenate
            # surrounding blocks with no separator, silently gluing every
            # paragraph/heading/etc together.
            j = i
            while j < n and lines[j].strip() == "":
                j += 1
            blocks.append(Block(kind="blank", start_line=i, end_line=j, raw_lines=lines[i:j]))
            i = j
            continue

        fence_m = _FENCE_RE.match(stripped)
        if fence_m:
            fence_char = fence_m.group(2)[0]
            fence_len = len(fence_m.group(2))
            j = i + 1
            while j < n:
                close_m = _FENCE_RE.match(lines[j].rstrip("\n"))
                if close_m and close_m.group(2)[0] == fence_char and len(close_m.group(2)) >= fence_len and not close_m.group(3).strip():
                    j += 1
                    break
                j += 1
            blocks.append(Block(kind="code_chunk", start_line=i, end_line=j, raw_lines=lines[i:j]))
            i = j
            continue

        div_m = _DIV_FENCE_RE.match(stripped)
        if div_m:
            colons = div_m.group(1)
            j = i + 1
            close_idx = None
            depth = 1
            while j < n:
                m2 = _DIV_FENCE_RE.match(lines[j].rstrip("\n"))
                if m2:
                    if len(m2.group(1)) >= len(colons) and not m2.group(2).strip():
                        depth -= 1
                        if depth == 0:
                            close_idx = j
                            break
                    else:
                        depth += 1
                j += 1
            if close_idx is None:
                # Unclosed div: treat rest of file as opaque, bail out.
                blocks.append(Block(kind="div_fence", start_line=i, end_line=n, raw_lines=lines[i:n]))
                i = n
                continue
            blocks.append(Block(kind="div_fence", start_line=i, end_line=i + 1, raw_lines=lines[i : i + 1]))
            blocks.extend(_parse_range(lines, i + 1, close_idx))
            blocks.append(Block(kind="div_fence", start_line=close_idx, end_line=close_idx + 1, raw_lines=lines[close_idx : close_idx + 1]))
            i = close_idx + 1
            continue

        if _HTML_COMMENT_START_RE.match(stripped):
            j = i
            while j < n and "-->" not in lines[j]:
                j += 1
            j = min(j + 1, n)
            blocks.append(Block(kind="html_comment", start_line=i, end_line=j, raw_lines=lines[i:j]))
            i = j
            continue

        heading_m = _HEADING_RE.match(stripped)
        if heading_m:
            dynamic, sens = _classify_prose(stripped)
            plain = markdown_to_plain(stripped)
            blocks.append(
                Block(
                    kind="heading",
                    start_line=i,
                    end_line=i + 1,
                    raw_lines=lines[i : i + 1],
                    level=len(heading_m.group(1)),
                    dynamic=dynamic,
                    syntax_sensitive=sens,
                    plain_text=plain,
                )
            )
            i += 1
            continue

        if "|" in stripped and i + 1 < n and "|" in lines[i + 1] and _TABLE_SEP_RE.match(lines[i + 1].rstrip("\n")):
            j = i + 2
            while j < n and lines[j].strip() != "" and "|" in lines[j]:
                j += 1
            header_cells = _split_table_row(stripped)
            body_rows = [_split_table_row(lines[k].rstrip("\n")) for k in range(i + 2, j)]
            blocks.append(
                Block(
                    kind="table",
                    start_line=i,
                    end_line=j,
                    raw_lines=lines[i:j],
                    cells=[header_cells] + body_rows,
                )
            )
            i = j
            continue

        list_m = _LIST_ITEM_RE.match(stripped)
        if list_m and len(list_m.group(1)) == 0:
            j = i + 1
            while j < n:
                nxt = lines[j]
                if nxt.strip() == "":
                    if j + 1 < n and (nxt.startswith(" ") or nxt.startswith("\t") or lines[j + 1].startswith(" ") or lines[j + 1].startswith("\t") or _LIST_ITEM_RE.match(lines[j + 1].rstrip("\n"))):
                        j += 1
                        continue
                    break
                nxt_m = _LIST_ITEM_RE.match(nxt.rstrip("\n"))
                if nxt_m and len(nxt_m.group(1)) == 0:
                    break
                if nxt.startswith(" ") or nxt.startswith("\t"):
                    j += 1
                    continue
                break
            item_lines = lines[i:j]
            item_text = "".join(item_lines)
            marker = list_m.group(1) + list_m.group(2) + " "
            content = item_text[len(marker) :]
            dynamic, sens = _classify_prose(item_text)
            has_nested_list = any(
                (_LIST_ITEM_RE.match(l.rstrip("\n")) and len(_LIST_ITEM_RE.match(l.rstrip("\n")).group(1)) > 0)
                for l in item_lines[1:]
            )
            if has_nested_list:
                sens = True
            plain = markdown_to_plain(content)
            blocks.append(
                Block(
                    kind="list_item",
                    start_line=i,
                    end_line=j,
                    raw_lines=item_lines,
                    dynamic=dynamic,
                    syntax_sensitive=sens,
                    plain_text=plain,
                    marker=marker,
                )
            )
            i = j
            continue

        j = i + 1
        while (
            j < n
            and lines[j].strip() != ""
            and not _FENCE_RE.match(lines[j].rstrip("\n"))
            and not _DIV_FENCE_RE.match(lines[j].rstrip("\n"))
            and not _HEADING_RE.match(lines[j].rstrip("\n"))
        ):
            j += 1
        para_lines = lines[i:j]
        para_text = "".join(para_lines)
        dynamic, sens = _classify_prose(para_text)
        if para_text.lstrip().startswith(">"):
            sens = True  # blockquote: preserve '>' prefixes, don't wholesale-replace
        plain = markdown_to_plain(para_text)
        blocks.append(
            Block(
                kind="para",
                start_line=i,
                end_line=j,
                raw_lines=para_lines,
                dynamic=dynamic,
                syntax_sensitive=sens,
                plain_text=plain,
            )
        )
        i = j

    return blocks


def parse_qmd(text: str) -> list[Block]:
    lines = text.splitlines(keepends=True)
    n = len(lines)
    blocks: list[Block] = []
    i = 0

    if n > 0 and lines[0].rstrip("\n") == "---":
        j = 1
        while j < n and lines[j].rstrip("\n") != "---":
            j += 1
        j = min(j + 1, n)
        blocks.append(Block(kind="yaml", start_line=0, end_line=j, raw_lines=lines[0:j]))
        i = j

    blocks.extend(_parse_range(lines, i, n))
    return blocks


def parse_qmd_file(path) -> list[Block]:
    from pathlib import Path

    return parse_qmd(Path(path).read_text())
