"""Apply the aligned docx changes (text edits, comments, new figures, table
edits) back onto the parsed qmd source, producing a new qmd text plus a
structured report of everything that was applied vs. flagged for manual
review.

Design principle: when in doubt, don't touch the qmd. Anything that can't
be patched with reasonable confidence (dynamic/computed content, quarto-only
syntax, structural table mismatches, content that couldn't be located at
all) is left alone and surfaced in the report instead of guessed at.
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .align import AlignmentResult, normalize
from .docx_extract import DocUnit
from .qmd_parser import Block, _classify_prose


@dataclass
class ReportItem:
    category: str
    detail: str


@dataclass
class PatchReport:
    applied_text_edits: list[ReportItem] = field(default_factory=list)
    applied_comments: list[ReportItem] = field(default_factory=list)
    applied_new_content: list[ReportItem] = field(default_factory=list)
    applied_images: list[ReportItem] = field(default_factory=list)
    applied_table_edits: list[ReportItem] = field(default_factory=list)
    needs_review: list[ReportItem] = field(default_factory=list)


def _comment_line(comment) -> str:
    excerpt = comment.anchor_text.strip()
    if len(excerpt) > 60:
        excerpt = excerpt[:57] + "..."
    excerpt_part = f' re: "{excerpt}"' if excerpt else ""
    return f"<!-- [{comment.author}]{excerpt_part}: {comment.message} -->\n"


def _table_cells_dynamic(cells: list[list[str]]) -> bool:
    for row in cells:
        for cell in row:
            d, s = _classify_prose(cell)
            if d or s:
                return True
    return False


def _rebuild_table(cells: list[list[str]]) -> list[str]:
    ncols = max(len(r) for r in cells)
    padded = [r + [""] * (ncols - len(r)) for r in cells]
    widths = [max(3, max(len(padded[r][c]) for r in range(len(padded)))) for c in range(ncols)]

    def fmt_row(row: list[str]) -> str:
        return "| " + " | ".join(cell.ljust(widths[c]) for c, cell in enumerate(row)) + " |\n"

    lines = [fmt_row(padded[0])]
    lines.append("|" + "|".join("-" * (w + 2) for w in widths) + "|\n")
    for row in padded[1:]:
        lines.append(fmt_row(row))
    return lines


class ImageNamer:
    def __init__(self, figures_dir: Path):
        self.figures_dir = figures_dir
        self.counter = 0

    def next_name(self, src_path: str) -> str:
        self.counter += 1
        ext = Path(src_path).suffix or ".png"
        return f"docx-figure-{self.counter}{ext}"


def apply_patch(
    qmd_text: str,
    blocks: list[Block],
    docx_units_by_index: dict[int, DocUnit],
    docx_tables: list[DocUnit],
    alignment: AlignmentResult,
    figures_dir: Path,
    qmd_dir: Path,
) -> tuple[str, PatchReport]:
    lines = qmd_text.splitlines(keepends=True)
    report = PatchReport()

    new_block_lines: dict[int, list[str]] = {}
    prefix_inserts: dict[int, list[str]] = {}
    suffix_inserts: dict[int, list[str]] = {}
    start_inserts: list[str] = []

    namer = ImageNamer(figures_dir)

    def block_label(b: Block) -> str:
        snippet = b.plain_text or b.raw_text.strip()
        snippet = snippet[:50] + ("..." if len(snippet) > 50 else "")
        return f"{b.kind} (line {b.start_line + 1}): {snippet!r}"

    def emit_images(unit: DocUnit, target_index: Optional[int]) -> None:
        for img in unit.new_images:
            src = Path(img.media_path)
            if not src.exists():
                continue
            figures_dir.mkdir(parents=True, exist_ok=True)
            new_name = namer.next_name(str(src))
            dst = figures_dir / new_name
            shutil.copy2(src, dst)
            try:
                rel = dst.relative_to(qmd_dir)
            except ValueError:
                rel = dst
            img_line = f"\n![]({rel.as_posix()})\n"
            if target_index is None:
                start_inserts.append(img_line)
            else:
                suffix_inserts.setdefault(target_index, []).append(img_line)
            report.applied_images.append(ReportItem("image", f"Added {rel.as_posix()} (new figure inserted in Word)"))

    def emit_comments(unit: DocUnit, target_index: Optional[int]) -> None:
        for c in unit.comments:
            line = _comment_line(c)
            if target_index is None:
                start_inserts.append(line)
            else:
                prefix_inserts.setdefault(target_index, []).append(line)
            report.applied_comments.append(
                ReportItem("comment", f"[{c.author}] on {c.anchor_text!r}: {c.message!r}")
            )

    matched_qmd_by_docx = {m.docx_index: m.qmd_index for m in alignment.matches}
    matched_docx_indices_sorted = sorted(matched_qmd_by_docx.keys())

    # --- 1) matched paragraphs: text edits, comments, inline new images ---
    for m in alignment.matches:
        unit = docx_units_by_index.get(m.docx_index)
        block = blocks[m.qmd_index]
        if unit is None:
            continue

        text_changed = normalize(unit.original_text) != normalize(unit.final_text)

        if text_changed:
            if block.dynamic or block.syntax_sensitive:
                report.needs_review.append(
                    ReportItem(
                        "text-edit-skipped",
                        f"{block_label(block)} looks like it contains computed/quarto-only "
                        f"syntax (inline code, cross-ref, citation, attribute, math, footnote, "
                        f"or blockquote) so it was left untouched. Docx now reads: "
                        f"{unit.final_text!r}",
                    )
                )
            else:
                if block.kind == "heading":
                    new_text = f"{'#' * (block.level or 1)} {unit.final_markdown}\n"
                elif block.kind == "list_item":
                    new_text = f"{block.marker}{unit.final_markdown}\n"
                else:
                    new_text = f"{unit.final_markdown}\n" if unit.final_markdown else ""
                new_block_lines[m.qmd_index] = [new_text] if new_text else []
                report.applied_text_edits.append(
                    ReportItem(
                        "text-edit",
                        f"{block_label(block)}\n    old: {unit.original_text!r}\n    new: {unit.final_text!r}",
                    )
                )

        emit_comments(unit, m.qmd_index)
        emit_images(unit, m.qmd_index)

    # --- 2) unmatched docx content: brand new paragraphs / images ---
    for docx_idx in sorted(alignment.unmatched_docx):
        unit = docx_units_by_index.get(docx_idx)
        if unit is None:
            continue
        anchor_qmd_index = None
        preceding = [d for d in matched_docx_indices_sorted if d < docx_idx]
        if preceding:
            anchor_qmd_index = matched_qmd_by_docx[preceding[-1]]

        # A paragraph is only confidently "brand new" if it has *no*
        # pre-edit reconstruction at all (100% of its content lives inside
        # a tracked insertion). If original_text is non-empty but still
        # failed to align, it's more likely unmatchable dynamic/computed
        # content (resolved cross-refs, citations, etc.) than genuinely new
        # text — inserting it blindly would risk duplicating content, so we
        # flag it for manual review instead.
        if unit.original_text.strip() and unit.final_text.strip():
            report.needs_review.append(
                ReportItem(
                    "unmatched-docx-content",
                    f"Docx {unit.kind} could not be confidently matched to any qmd block "
                    f"(likely computed/quarto-only content whose rendered text doesn't match "
                    f"the source, e.g. resolved cross-references or citations): "
                    f"{unit.final_text!r}. Not auto-inserted — check manually to avoid duplication.",
                )
            )
            emit_comments(unit, anchor_qmd_index)
            emit_images(unit, anchor_qmd_index)
            continue

        if unit.final_text.strip():
            content_line = f"\n{unit.final_markdown}\n"
            if anchor_qmd_index is None:
                start_inserts.append(content_line)
            else:
                suffix_inserts.setdefault(anchor_qmd_index, []).append(content_line)
            report.applied_new_content.append(
                ReportItem("new-paragraph", f"Inserted new content from Word: {unit.final_text!r}")
            )

        emit_comments(unit, anchor_qmd_index)
        emit_images(unit, anchor_qmd_index)

    # --- 3) qmd content that no longer has a docx counterpart ---
    for qmd_idx in sorted(alignment.unmatched_qmd):
        block = blocks[qmd_idx]
        report.needs_review.append(
            ReportItem(
                "not-found-in-docx",
                f"{block_label(block)} could not be matched to anything in the modified docx "
                f"(it may have been deleted in Word, or it contains quarto-only syntax that "
                f"prevented matching). Left untouched — check manually.",
            )
        )

    # --- 4) tables, paired by order ---
    qmd_tables = [(i, b) for i, b in enumerate(blocks) if b.kind == "table"]
    for i, (qmd_idx, block) in enumerate(qmd_tables):
        if i >= len(docx_tables):
            report.needs_review.append(
                ReportItem("table-unmatched", f"{block_label(block)} has no corresponding table in the docx (by position). Left untouched.")
            )
            continue
        docx_table = docx_tables[i]
        grid = docx_table.table_rows
        if not grid or len(grid) != len(block.cells) or any(len(r) != len(block.cells[0]) for r in grid):
            report.needs_review.append(
                ReportItem(
                    "table-shape-mismatch",
                    f"{block_label(block)}: row/column count differs between qmd and docx table "
                    f"(rows added/removed?). Left untouched — edit manually.",
                )
            )
            continue

        if _table_cells_dynamic(block.cells):
            report.needs_review.append(
                ReportItem("table-skipped", f"{block_label(block)} contains computed/quarto-only content; left untouched.")
            )
            continue

        any_changed = False
        new_cells: list[list[str]] = []
        for r, row in enumerate(grid):
            new_row = []
            for c, cell_unit in enumerate(row):
                orig_qmd_cell = block.cells[r][c]
                if normalize(cell_unit.original_text) != normalize(orig_qmd_cell):
                    # Sanity check failed: docx table doesn't line up with the
                    # qmd table the way we expect. Bail out on this table.
                    any_changed = "mismatch"
                    break
                if normalize(cell_unit.original_text) != normalize(cell_unit.final_text):
                    any_changed = True
                    new_row.append(cell_unit.final_markdown.replace("|", "\\|"))
                else:
                    new_row.append(orig_qmd_cell)
            if any_changed == "mismatch":
                break
            new_cells.append(new_row)

        if any_changed == "mismatch":
            report.needs_review.append(
                ReportItem(
                    "table-content-mismatch",
                    f"{block_label(block)}: existing cell text didn't match the docx table as expected; left untouched.",
                )
            )
            continue
        if any_changed:
            new_block_lines[qmd_idx] = _rebuild_table(new_cells)
            report.applied_table_edits.append(ReportItem("table-edit", f"Updated cells in {block_label(block)}"))

        for row in grid:
            for cell_unit in row:
                emit_comments(cell_unit, qmd_idx)

    if len(docx_tables) > len(qmd_tables):
        for extra in docx_tables[len(qmd_tables):]:
            report.needs_review.append(
                ReportItem("table-extra-in-docx", "A table exists in the docx with no positional counterpart in the qmd; add it manually.")
            )

    # --- assemble final text ---
    out: list[str] = []
    out.extend(start_inserts)
    for idx, block in enumerate(blocks):
        out.extend(prefix_inserts.get(idx, []))
        out.extend(new_block_lines.get(idx, block.raw_lines))
        out.extend(suffix_inserts.get(idx, []))

    return "".join(out), report
