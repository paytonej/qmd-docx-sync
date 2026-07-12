# qmd-docx-sync report

Source qmd: `sample.qmd`
Modified docx: `demo_reviewed.docx`
Output qmd: `sample.synced.qmd`

## Text edits applied (2)

- para (line 8): 'The quick brown fox jumps over the lazy dog.'
      old: 'The  quick brown fox jumps over the lazy dog.'
      new: 'The very quick brown fox jumps over the  dog.'
- list_item (line 17): 'Second item'
      old: 'Second item'
      new: 'Second item (updated)'

## Comments inserted (2)

- [Reviewer] on 'quick brown fox': 'Is this the right animal?'
- [Reviewer] on 'First item': 'Should this be first or last?'

## New figures added (1)

- Added images/docx-figure-1.png (new figure inserted in Word)

## New content inserted (1)

- Inserted new content from Word: 'This paragraph is entirely new, added directly in Word.'

## Table edits applied (1)

- Updated cells in table (line 20): '| Name | Score |\n|------|-------|\n| A    | 1     |...'

## ⚠ Needs manual review (1)

- para (line 10): 'This is computed inline: r mean(x) and normal text...' looks like it contains computed/quarto-only syntax (inline code, cross-ref, citation, attribute, math, footnote, or blockquote) so it was left untouched. Docx now reads: 'This is computed inline: exactly 3.5 and normal text.'

