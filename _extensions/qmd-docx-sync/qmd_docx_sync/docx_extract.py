"""Turn a pandoc AST (extracted with --track-changes=all) into a flat,
ordered list of DocUnit objects: paragraphs/headings/list-items/table cells
with their pre-edit ("original") and post-edit ("final") plain text and
markdown, plus any comments and newly-inserted images anchored to them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .pandoc_ast import docx_to_ast, inlines_to_markdown, table_grid_cells


@dataclass
class Comment:
    comment_id: str
    author: str
    date: str
    message: str
    anchor_text: str


@dataclass
class NewImage:
    media_path: str  # path on disk (already extracted by pandoc)


@dataclass
class DocUnit:
    kind: str  # "para" | "heading" | "list_item" | "table"
    index: int  # position in the flat docx sequence
    level: Optional[int] = None  # heading level
    original_text: str = ""  # plain text reconstructed pre-edit (for matching)
    final_text: str = ""  # plain text post-edit (accepted changes)
    final_markdown: str = ""  # post-edit content rendered back to markdown
    comments: list[Comment] = field(default_factory=list)
    new_images: list[NewImage] = field(default_factory=list)
    # For kind == "table": grid of per-cell DocUnit-like dicts
    table_rows: list[list["DocUnit"]] = field(default_factory=list)


class _InlineWalker:
    """Recursively resolves a list of pandoc Inline nodes, in either
    'final' (insertions kept, deletions dropped) or 'original' (deletions
    kept, insertions dropped) mode, collecting plain text, images, and
    comments as it goes.
    """

    def __init__(self, mode: str):
        assert mode in ("final", "original")
        self.mode = mode
        self.buf: list[str] = []
        self.images: list[NewImage] = []
        self.comments: list[Comment] = []
        self._open_comments: dict[str, dict[str, Any]] = {}
        self._ins_depth = 0
        self._del_depth = 0

    @property
    def text(self) -> str:
        return "".join(self.buf).strip()

    def _emit(self, s: str) -> None:
        if self._skip():
            return
        self.buf.append(s)

    def _skip(self) -> bool:
        if self.mode == "final" and self._del_depth > 0:
            return True
        if self.mode == "original" and self._ins_depth > 0:
            return True
        return False

    def walk(self, inlines: list[dict]) -> None:
        for node in inlines or []:
            self._visit(node)

    def _visit(self, node: dict) -> None:
        t = node.get("t")
        c = node.get("c")

        if t == "Str":
            self._emit(c)
        elif t in ("Space", "SoftBreak"):
            self._emit(" ")
        elif t == "LineBreak":
            self._emit(" ")
        elif t in ("Emph", "Strong", "Strikeout", "Superscript", "Subscript", "SmallCaps", "Underline"):
            self.walk(c)
        elif t == "Quoted":
            self.walk(c[1])
        elif t == "Cite":
            self.walk(c[1])
        elif t == "Code":
            self._emit(c[1])
        elif t == "Math":
            self._emit(c[1])
        elif t == "RawInline":
            pass
        elif t == "Link":
            self.walk(c[1])
        elif t == "Image":
            if not self._skip():
                target = c[2][0] if len(c) > 2 else ""
                is_insertion = self._ins_depth > 0
                if self.mode == "final" and is_insertion:
                    self.images.append(NewImage(media_path=target))
        elif t == "Note":
            pass  # footnote body handled separately; skip for text purposes
        elif t == "Span":
            attr = c[0]
            classes = attr[1] if len(attr) > 1 else []
            kvs = dict(attr[2]) if len(attr) > 2 else {}
            children = c[1]
            if "insertion" in classes:
                self._ins_depth += 1
                self.walk(children)
                self._ins_depth -= 1
            elif "deletion" in classes:
                self._del_depth += 1
                self.walk(children)
                self._del_depth -= 1
            elif "comment-start" in classes:
                cid = kvs.get("id", "")
                message_walker = _InlineWalker(self.mode)
                message_walker.walk(children)
                self._open_comments[cid] = {
                    "author": kvs.get("author", "Unknown"),
                    "date": kvs.get("date", ""),
                    "message": message_walker.text,
                    "start_offset": len("".join(self.buf)),
                }
            elif "comment-end" in classes:
                cid = kvs.get("id", "")
                opened = self._open_comments.pop(cid, None)
                if opened is not None:
                    anchor = "".join(self.buf)[opened["start_offset"] :].strip()
                    self.comments.append(
                        Comment(
                            comment_id=cid,
                            author=opened["author"],
                            date=opened["date"],
                            message=opened["message"],
                            anchor_text=anchor,
                        )
                    )
                self.walk(children)
            else:
                self.walk(children)
        else:
            # Unknown inline type: best-effort ignore.
            pass


def _filtered_inlines_for_markdown(inlines: list[dict], mode: str) -> list[dict]:
    """Rebuild an Inline list with deletions dropped (final mode) or
    insertions dropped (original mode), and comment spans unwrapped to
    just their anchored content, so it can be handed to pandoc's markdown
    writer to regenerate clean replacement text.
    """
    out: list[dict] = []
    for node in inlines or []:
        t = node.get("t")
        c = node.get("c")
        if t == "Span":
            attr = c[0]
            classes = attr[1] if len(attr) > 1 else []
            children = c[1]
            if "insertion" in classes:
                if mode == "final":
                    out.extend(_filtered_inlines_for_markdown(children, mode))
                continue
            if "deletion" in classes:
                if mode == "original":
                    out.extend(_filtered_inlines_for_markdown(children, mode))
                continue
            if "comment-start" in classes or "comment-end" in classes:
                continue
            out.append({"t": "Span", "c": [attr, _filtered_inlines_for_markdown(children, mode)]})
        elif t in ("Emph", "Strong", "Strikeout", "Superscript", "Subscript", "SmallCaps", "Underline"):
            out.append({"t": t, "c": _filtered_inlines_for_markdown(c, mode)})
        elif t == "Link":
            out.append({"t": "Link", "c": [c[0], _filtered_inlines_for_markdown(c[1], mode), c[2]]})
        else:
            out.append(node)
    return out


def _resolve(inlines: list[dict], mode: str) -> _InlineWalker:
    w = _InlineWalker(mode)
    w.walk(inlines)
    return w


def _block_inline_content(block: dict) -> Optional[list[dict]]:
    t = block.get("t")
    if t in ("Para", "Plain"):
        return block["c"]
    if t == "Header":
        return block["c"][2]
    return None


def extract_doc_units(docx_path: Path, media_dir: Path) -> list[DocUnit]:
    ast = docx_to_ast(docx_path, media_dir)
    blocks = ast["blocks"]
    units: list[DocUnit] = []
    idx = 0

    def make_unit_from_inlines(kind: str, inlines: list[dict], level: Optional[int] = None) -> DocUnit:
        nonlocal idx
        final_w = _resolve(inlines, "final")
        orig_w = _resolve(inlines, "original")
        final_md = inlines_to_markdown(_filtered_inlines_for_markdown(inlines, "final"))
        u = DocUnit(
            kind=kind,
            index=idx,
            level=level,
            original_text=orig_w.text,
            final_text=final_w.text,
            final_markdown=final_md,
            comments=final_w.comments,
            new_images=final_w.images,
        )
        idx += 1
        return u

    def handle_list(items: list[list[dict]]) -> None:
        for item_blocks in items:
            for b in item_blocks:
                inl = _block_inline_content(b)
                if inl is not None:
                    units.append(make_unit_from_inlines("list_item", inl))
                elif b.get("t") in ("BulletList", "OrderedList"):
                    sub_items = b["c"] if b["t"] == "BulletList" else b["c"][1]
                    handle_list(sub_items)

    def handle_table(block: dict) -> None:
        nonlocal idx
        grid: list[list[DocUnit]] = []
        for row in table_grid_cells(block):
            row_units = []
            for cell_blocks in row:
                # A cell is a list of blocks; concatenate inline content of
                # its first Para/Plain block (typical simple-table case).
                cell_inlines: list[dict] = []
                for cb in cell_blocks:
                    inl = _block_inline_content(cb)
                    if inl is not None:
                        cell_inlines.extend(inl)
                row_units.append(make_unit_from_inlines("table_cell", cell_inlines))
            grid.append(row_units)
        table_unit = DocUnit(kind="table", index=idx, table_rows=grid)
        idx += 1
        units.append(table_unit)

    for block in blocks:
        t = block.get("t")
        if t in ("Para", "Plain"):
            units.append(make_unit_from_inlines("para", block["c"]))
        elif t == "Header":
            units.append(make_unit_from_inlines("heading", block["c"][2], level=block["c"][0]))
        elif t in ("BulletList", "OrderedList"):
            items = block["c"] if t == "BulletList" else block["c"][1]
            handle_list(items)
        elif t == "Table":
            handle_table(block)
        elif t == "BlockQuote":
            for b in block["c"]:
                inl = _block_inline_content(b)
                if inl is not None:
                    units.append(make_unit_from_inlines("para", inl))
        else:
            # CodeBlock, RawBlock, HorizontalRule, Div wrapper, etc: skip,
            # these don't carry editable prose in the docx.
            continue

    return units
