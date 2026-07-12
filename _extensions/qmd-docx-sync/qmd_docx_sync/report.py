from __future__ import annotations

from .patch import PatchReport


def render_report(report: PatchReport, qmd_path: str, docx_path: str, out_path: str) -> str:
    lines = ["# qmd-docx-sync report", "", f"Source qmd: `{qmd_path}`", f"Modified docx: `{docx_path}`", f"Output qmd: `{out_path}`", ""]

    def section(title: str, items) -> None:
        lines.append(f"## {title} ({len(items)})")
        lines.append("")
        if not items:
            lines.append("_none_")
        for it in items:
            detail = it.detail.replace("\n", "\n  ")
            lines.append(f"- {detail}")
        lines.append("")

    section("Text edits applied", report.applied_text_edits)
    section("Comments inserted", report.applied_comments)
    section("New figures added", report.applied_images)
    section("New content inserted", report.applied_new_content)
    section("Table edits applied", report.applied_table_edits)
    section("⚠ Needs manual review", report.needs_review)

    return "\n".join(lines) + "\n"
