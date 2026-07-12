#!/usr/bin/env python3
"""Convenience entry point for the qmd-docx-sync extension.

Installed by `quarto add paytonej/qmd-docx-sync` into
_extensions/qmd-docx-sync/ of your project. Invoke it directly with
Python, or via Quarto's `quarto run` command.

Usage:
    python3 _extensions/qmd-docx-sync/sync.py original.qmd reviewed.docx -o original.updated.qmd
    quarto run _extensions/qmd-docx-sync/sync.py original.qmd reviewed.docx -o original.updated.qmd

Requires pandoc >= 2.0 on PATH. No Python packages beyond the standard
library are required.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qmd_docx_sync.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
