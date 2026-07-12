"""Align the flat sequence of docx text DocUnits (paragraphs, headings,
list items — tables are handled separately) against the flat sequence of
prose Blocks parsed from the .qmd, so we know which qmd block each docx
paragraph's edits should be applied to.

Core idea: a docx paragraph's *original_text* (insertions stripped,
deletions kept) reconstructs what pandoc would have produced when the qmd
was first rendered. If nothing but inline edits happened, original_text
will match the qmd block's plain_text almost exactly, so treating both
sequences as token streams and running difflib's LCS-based SequenceMatcher
lines them up automatically — including paragraphs that were edited,
since we compare against the *pre-edit* reconstruction, not the final
text.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Optional

from .docx_extract import DocUnit
from .qmd_parser import Block

_WS_RE = re.compile(r"\s+")


def normalize(text: str) -> str:
    return _WS_RE.sub(" ", text).strip().lower()


@dataclass
class Match:
    docx_index: int
    qmd_index: int
    confidence: str  # "exact" | "fuzzy"


@dataclass
class AlignmentResult:
    matches: list[Match]
    unmatched_docx: list[int]  # docx units with no qmd counterpart (new content)
    unmatched_qmd: list[int]  # qmd blocks with no docx counterpart (review needed)


def align(docx_units: list[DocUnit], qmd_blocks: list[Block]) -> AlignmentResult:
    matchable_qmd = [(i, b) for i, b in enumerate(qmd_blocks) if b.matchable]
    text_units = [u for u in docx_units if u.kind != "table"]

    a_texts = [normalize(u.original_text) for u in text_units]
    b_texts = [normalize(b.plain_text) for _, b in matchable_qmd]

    sm = difflib.SequenceMatcher(None, a_texts, b_texts, autojunk=False)
    matches: list[Match] = []
    unmatched_docx: list[int] = []
    unmatched_qmd: list[int] = []

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                a_idx = i1 + offset
                b_idx = j1 + offset
                matches.append(
                    Match(
                        docx_index=text_units[a_idx].index,
                        qmd_index=matchable_qmd[b_idx][0],
                        confidence="exact",
                    )
                )
        else:
            a_slice = list(range(i1, i2))
            b_slice = list(range(j1, j2))
            paired_a: set[int] = set()
            paired_b: set[int] = set()
            for ai in a_slice:
                best_bj, best_ratio = None, 0.0
                for bj in b_slice:
                    if bj in paired_b:
                        continue
                    ratio = difflib.SequenceMatcher(None, a_texts[ai], b_texts[bj], autojunk=False).ratio()
                    if ratio > best_ratio:
                        best_ratio, best_bj = ratio, bj
                if best_bj is not None and best_ratio >= 0.55:
                    matches.append(
                        Match(
                            docx_index=text_units[ai].index,
                            qmd_index=matchable_qmd[best_bj][0],
                            confidence="fuzzy",
                        )
                    )
                    paired_a.add(ai)
                    paired_b.add(best_bj)
            for ai in a_slice:
                if ai not in paired_a:
                    unmatched_docx.append(text_units[ai].index)
            for bj in b_slice:
                if bj not in paired_b:
                    unmatched_qmd.append(matchable_qmd[bj][0])

    return AlignmentResult(matches=matches, unmatched_docx=unmatched_docx, unmatched_qmd=unmatched_qmd)
