# qmd-docx-sync

> A Quarto extension that pulls Word tracked-changes edits, comments, and new figures made on a `.docx` that was originally rendered from a Quarto `.qmd`, and puts them back into the `.qmd` source.

![Quarto](https://img.shields.io/badge/quarto-%3E%3D1.2.0-75AADB)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Pandoc](https://img.shields.io/badge/pandoc-%3E%3D2.0-orange)
![License](https://img.shields.io/badge/license-GPL--3.0-green)
![Status](https://img.shields.io/badge/status-experimental-yellow)

**Primary use case**: Let's say you are collaborating on a document with a coauthor who is not a quarto user. You send them a `.docx` render of the document, and they send back a revision that they completed with MS Word. You want to incorporate their changes and comments back into your `.qmd`. No dedicated tool for this seems to exist yet in the Quarto/pandoc ecosystem. This tool reconstructs the qmd/docx mapping by diffing text, so it works on a docx that already exists from a plain `quarto render`, with no special embedding step required up front.

## Table of contents

- [Why this exists](#why-this-exists)
- [Features](#features)
- [Installation](#installation)
- [Quick start](#quick-start)
- [Example](#example)
- [How it works](#how-it-works)
- [CLI reference](#cli-reference)
- [What gets auto-applied vs. flagged for review](#what-gets-auto-applied-vs-flagged-for-review)
- [Known limitations](#known-limitations)
- [Project structure](#project-structure)
- [Prior art](#prior-art)
- [License](#license)

## Why this exists

A common workflow: render a `.qmd` to `.docx` with Quarto, send it to a collaborator, they mark it up in Word with tracked changes and comments (maybe dropping in a figure or two), and send it back. Getting that feedback back into the `.qmd` (the file you actually keep under version control) would otherwise be a manual copy-paste job. Because you (and I) are error prone, lazy, or both, you want to do this programmatically.

It's packaged as a **Quarto extension** so it installs cleanly into any Quarto project with one command and travels with the project in version control, even though the sync step itself runs outside the normal `quarto render` pipeline (it operates on a `docx` someone has already marked up in Microsoft Word, so it can't run as a render-time filter).

## Features

- [x] Applies MS Word tracked insertions/deletions back into the matching qmd paragraph, heading, or list item
- [x] Converts Word comments into inline `<!-- [Author]: ... -->` HTML comments anchored at the right spot
- [x] Pulls new images inserted directly in Word into a figures folder and references them with `![]()`
- [x] Detects and inserts brand-new paragraphs added in Word
- [x] Applies cell-level edits to simple pipe tables and re-renders them with clean column alignment
- [x] Understands Quarto structure. Recognizes YAML front matter, fenced code chunks, div fences (`:::`), callouts — and leaves it untouched
- [x] Refuses to guess on anything code-generated, cross-referenced, or cited. Flags it in a report instead of corrupting your source
- [x] Installs like any other Quarto extension (`quarto add`), no `pip install` required — only a `pandoc` binary on `PATH`

## Installation

Requires **Quarto ≥ 1.2**, **Python 3.10+**, and **[pandoc](https://pandoc.org/installing.html) ≥ 2.0** on your `PATH`.

From the root of your Quarto project:

```bash
quarto add paytonej/qmd-docx-sync
```

This downloads the extension into `_extensions/qmd-docx-sync/` in your project. Follow prompts. Then commit `_extensions/` to version control along with the rest of your project.

You can also target a specific release or branch:

```bash
quarto add paytonej/qmd-docx-sync@v0.1.0
```

This tool only uses the Python standard library plus the `pandoc` binary, which you have on your system already if you have installed quarto. (`python-docx` and `Pillow` are only used by the demo script in `example/`, not by the tool itself.)

## Quick start

```bash
python3 _extensions/qmd-docx-sync/sync.py report.qmd report-reviewed.docx -o report.updated.qmd
```

or via Quarto's own script runner:

```bash
quarto run _extensions/qmd-docx-sync/sync.py report.qmd report-reviewed.docx -o report.updated.qmd
```

This produces:

| File | Contents |
|---|---|
| `report.updated.qmd` | The patched source |
| `report.updated.qmd.report.md` | Everything applied, plus anything flagged for manual review |
| `images/docx-figure-*.png` | Any new figures Word inserted |

> [!IMPORTANT]
> You might want to treat this as a draft-assist tool, not an automatic merge. This version worked on the document I needed it for, but hasn't been tested extensively. You probably should run it against a qmd that's checked into git, review the diff, and read the report before trusting the output!

## Example

Try it without Quarto or Word installed — `example/` ships a self-contained demo:

```bash
cd example
python3 build_demo_docx.py                       # builds demo_reviewed.docx (needs python-docx + Pillow)
python3 ../_extensions/qmd-docx-sync/sync.py sample.qmd demo_reviewed.docx -o sample.synced.qmd
```

`sample.qmd` (excerpt) before:

```markdown
The quick brown fox jumps over the lazy dog.

::: {.callout-note}
Note block content here.
:::

- First item
- Second item
- Third item

| Name | Score |
|------|-------|
| A    | 1     |
| B    | 2     |
```

`sample.synced.qmd` after running the tool against a docx with tracked changes, two comments, a new figure, and a couple of table edits:

```markdown
<!-- [Reviewer] re: "quick brown fox": Is this the right animal? -->
The very quick brown fox jumps over the dog.

::: {.callout-note}
Note block content here.

This paragraph is entirely new, added directly in Word.

![](images/docx-figure-1.png)
:::

<!-- [Reviewer] re: "First item": Should this be first or last? -->
- First item
- Second item (updated)
- Third item

| Name  | Points |
|-------|--------|
| Apple | 1      |
| B     | 2      |
```

Note the div fences (`:::`) stayed exactly where they were, the tracked insertion/deletion collapsed into clean final text, and both comments landed right before the content they were anchored to.

## How it works

```mermaid
flowchart LR
    A[modified .docx] -->|pandoc --track-changes=all| B[pandoc AST]
    B --> C[docx_extract.py\nparagraphs, comments, images, tables]
    D[original .qmd] -->|qmd_parser.py| E[ordered qmd blocks]
    C --> F[align.py\nmatch docx <-> qmd blocks]
    E --> F
    F --> G[patch.py\napply edits, comments, figures, tables]
    G --> H[updated .qmd]
    G --> I[sync-report.md]
```

1. **Extract** — `pandoc --track-changes=all` turns every tracked insertion/deletion/comment in the docx into tagged spans in pandoc's JSON AST. From this we reconstruct both the *final* (edited) text and the *original* (pre-edit) text for every paragraph, heading, list item, and table cell.
2. **Parse** — the `.qmd` is split into ordered blocks (paragraphs, headings, list items, tables), with YAML front matter, code chunks, div fences, and raw HTML kept opaque and untouched. Div *contents* are parsed recursively, so prose inside callouts is still matchable — only the fence lines themselves are protected.
3. **Align** — the docx paragraphs' *pre-edit* reconstructed text is matched against the qmd blocks' text using sequence alignment (`difflib`). Because matching happens against the pre-edit version, edited paragraphs still line up with their qmd source even though the wording changed.
4. **Patch** — matched blocks get their text rewritten, new paragraphs/images get inserted at the right spot, table cells get updated, and comments get dropped in as inline HTML comments.
5. **Report** — anything not confidently handled is left untouched in the qmd and written to a separate report instead of being guessed at.

## CLI reference

```
usage: qmd-docx-sync [-h] [-o OUTPUT] [--figures-dir FIGURES_DIR]
                      [--report REPORT] [--in-place]
                      qmd docx
```

| Flag | Default | Purpose |
|---|---|---|
| `qmd` | — | Original `.qmd` source file |
| `docx` | — | Modified `.docx` with tracked changes/comments |
| `-o, --output PATH` | `<qmd>.synced.qmd` | Where to write the patched qmd |
| `--in-place` | off | Overwrite the original qmd instead of writing a new file |
| `--figures-dir PATH` | `<qmd-dir>/images` | Where new Word-inserted images are saved |
| `--report PATH` | `<output>.report.md` | Where the sync report is written |

## What gets auto-applied vs. flagged for review

**Applied automatically:**

- Tracked insertions/deletions in plain prose paragraphs, headings, and list items (bold/italic/links preserved via pandoc's markdown writer)
- Word comments, inserted as `<!-- [Author] re: "anchor text": message -->`
- New images inserted directly in Word, copied into the figures directory and referenced with `![]()`
- Brand-new paragraphs added wholesale in Word
- Table cell edits in simple single-line pipe tables with unchanged row/column counts

**Left untouched and reported instead**, because guessing wrong would silently corrupt the source:

| Content type | Why it's skipped |
|---|---|
| Inline executable code (`` `r x` ``, `` `{python} x` ``) | Docx shows a *computed result*, not the source expression |
| Cross-references (`@fig-x`) and citations (`[@key]`) | Docx shows resolved text ("Figure 1", "(Smith 2020)"), not the qmd syntax |
| Shortcodes (`{{< ... >}}`) | Rendered away entirely before reaching Word |
| Header attributes (`{#id}`, `{.class}`), footnotes (`[^note]`), math (`$...$`), raw HTML, blockquotes | Formatting metadata that doesn't survive the round trip through Word |
| Tables with changed row/column counts, or cells containing any of the above | Structural changes are higher-risk than cell text edits |
| Docx content that can't be confidently matched but isn't 100% new text | Guards against duplicating content that just *renders* differently (e.g. resolved citations) rather than being newly written |

Check the `⚠ Needs manual review` section of the generated report for all flagged items.

## Known limitations

- The only use-case considered is the `docx` $\rightarrow$ `qmd` sync.
- Only sync with `docx` is considered, not with `pdf` or other possible Quarto outputs.
- I have only tested this with MS Word. It may or may not work with LibreOffice or other word processors.
- Paragraph-granularity diffing only: splitting one paragraph into two, or merging two into one, usually shows up as one match plus one unmatched/new item rather than a clean split/merge.
- No move detection: content cut from one place and pasted elsewhere is treated as an edit at the original position, not a move.
- Nested lists: only top-level list items are matched individually; an item containing a nested sub-list is left untouched to avoid corrupting the nested structure.
- Simple tables only — multi-line ("grid") tables and merged cells aren't supported.
- Not a full CommonMark parser — the qmd splitter is a pragmatic line-based scanner. Unusual formatting may be segmented differently than a real markdown parser would.
- Comment placement is approximate: comments land immediately before the matched block, not at a character-accurate position within it.
- Not a render-time filter: this extension doesn't hook into `quarto render`. It has to be invoked manually (or from your own script/CI step) after you receive a reviewed docx back, since that step happens outside any single render. (Actually, I think this might be a feature and not a limitation!)

## Project structure

```
qmd-docx-sync/                       (repo root)
├── README.md
├── LICENSE
├── example/
│   ├── sample.qmd
│   ├── build_demo_docx.py           generates a demo docx with tracked changes
│   └── ...
└── _extensions/
    └── qmd-docx-sync/                installed into consuming projects via `quarto add`
        ├── _extension.yml
        ├── sync.py                   entry point (python3 sync.py ... / quarto run sync.py ...)
        └── qmd_docx_sync/
            ├── __main__.py
            ├── cli.py                 argument parsing, orchestration
            ├── pandoc_ast.py          subprocess wrapper around pandoc
            ├── docx_extract.py        pandoc AST -> DocUnit (paragraphs/comments/images/tables)
            ├── qmd_parser.py          .qmd -> ordered Block list
            ├── align.py               docx <-> qmd block matching
            ├── patch.py               applies edits, builds the report
            └── report.py              renders the markdown report
```

## Prior art / other possibly relevant projects

Checked before building this, it's entirely possible something else already exists that I missed:

- **[redoc](https://github.com/noamross/redoc)** (R) — closest analog. Roundtrips R Markdown through Word by embedding the source inside the docx at render time. Doesn't support `.qmd`, and only works if you render through it from the start.
- **[Quartorium](https://github.com/andjar/quartorium)** — a live collaborative WYSIWYG editor for `.qmd` with git-backed review. A different workflow entirely — no Word/docx roundtrip.
- **[pandoc-comment-extractor](https://github.com/qq3g7bad/pandoc-comment-extractor)** — Lua filters that roundtrip *comments only* between markdown and docx. Doesn't handle tracked text changes, figures, or Quarto syntax.
- **[trackdown](https://github.com/ClaudioZandonella/trackdown)** (R) — roundtrips Rmd/qmd through Google Docs, not Word.
- [quarto-dev/quarto-cli discussion #7628](https://github.com/quarto-dev/quarto-cli/discussions/7628) — the same question asked in the Quarto community; the answer at the time was "maybe via pandoc, but no dedicated tool."
  $\rightarrow$ `qmd-docx-sync` fills this gap, built directly on pandoc's `--track-changes` AST output plus a Quarto-aware block matcher.

## Troubleshooting

**"pandoc was not found on PATH"** — If you have Quarto installed and `quarto render` works fine, this tool will automatically fall back to Quarto's bundled pandoc (via `quarto run`) the first time it can't find a standalone `pandoc` binary, so this error should now be rare. If you still hit it:

- Confirm `quarto` itself is on `PATH`: `quarto --version`.
- Confirm Quarto can run scripts: `quarto run --help` should print usage, not an error.
- As a fallback, install standalone pandoc directly (e.g., `brew install pandoc` on macOS) so it's on `PATH` independent of Quarto.

## License

[GPL-3.0](LICENSE) 