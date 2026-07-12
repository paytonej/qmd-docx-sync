from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from .align import align
from .docx_extract import extract_doc_units
from .pandoc_ast import PandocNotFoundError, check_pandoc
from .patch import apply_patch
from .qmd_parser import parse_qmd
from .report import render_report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="qmd-docx-sync",
        description=(
            "Pull Word tracked-changes edits, comments, and new figures made on a "
            "docx (rendered from a Quarto .qmd) back into the .qmd source."
        ),
    )
    parser.add_argument("qmd", type=Path, help="Original .qmd source file")
    parser.add_argument("docx", type=Path, help="Modified .docx file (with tracked changes/comments)")
    parser.add_argument("-o", "--output", type=Path, default=None, help="Output .qmd path (default: <qmd>.synced.qmd)")
    parser.add_argument("--figures-dir", type=Path, default=None, help="Where to save new figures pulled from the docx (default: <qmd-dir>/images)")
    parser.add_argument("--report", type=Path, default=None, help="Path for the markdown sync report (default: <output>.report.md)")
    parser.add_argument("--in-place", action="store_true", help="Overwrite the original .qmd instead of writing a new file")
    args = parser.parse_args(argv)

    try:
        check_pandoc()
    except PandocNotFoundError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    if not args.qmd.exists():
        print(f"error: qmd file not found: {args.qmd}", file=sys.stderr)
        return 2
    if not args.docx.exists():
        print(f"error: docx file not found: {args.docx}", file=sys.stderr)
        return 2

    output_path = args.qmd if args.in_place else (args.output or args.qmd.with_suffix(".synced.qmd"))
    report_path = args.report or output_path.with_suffix(output_path.suffix + ".report.md")
    figures_dir = args.figures_dir or (args.qmd.parent / "images")

    qmd_text = args.qmd.read_text()
    blocks = parse_qmd(qmd_text)

    with tempfile.TemporaryDirectory() as tmp:
        media_dir = Path(tmp) / "media"
        docx_units = extract_doc_units(args.docx, media_dir)

        docx_tables = [u for u in docx_units if u.kind == "table"]
        docx_units_by_index = {u.index: u for u in docx_units if u.kind != "table"}
        alignment_units = [u for u in docx_units if u.kind != "table"]

        alignment = align(alignment_units, blocks)
        new_text, report = apply_patch(
            qmd_text=qmd_text,
            blocks=blocks,
            docx_units_by_index=docx_units_by_index,
            docx_tables=docx_tables,
            alignment=alignment,
            figures_dir=figures_dir,
            qmd_dir=args.qmd.parent,
        )

    output_path.write_text(new_text)
    report_text = render_report(report, str(args.qmd), str(args.docx), str(output_path))
    report_path.write_text(report_text)

    n_review = len(report.needs_review)
    print(f"Wrote {output_path}")
    print(f"Wrote {report_path}")
    print(
        f"Applied: {len(report.applied_text_edits)} text edits, "
        f"{len(report.applied_comments)} comments, "
        f"{len(report.applied_images)} new figures, "
        f"{len(report.applied_new_content)} new paragraphs, "
        f"{len(report.applied_table_edits)} table edits."
    )
    if n_review:
        print(f"{n_review} item(s) need manual review — see {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
