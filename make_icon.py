#!/usr/bin/env python3
"""Write docs/logo.ico from the drawn logo – used before packaging.

The logo lives in code (vireo/ui/logo.py), so the icon is generated instead of
being kept as a binary in the repository.
"""

from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from PyQt6.QtWidgets import QApplication  # noqa: E402

from vireo.ui.logo import logo_pixmap  # noqa: E402
from vireo.ui.theme import AURORA  # noqa: E402


def main() -> int:
    app = QApplication([])  # noqa: F841 - kept alive while the logo is drawn
    path = os.path.join(ROOT, "docs", "logo.ico")
    saved = logo_pixmap(AURORA, 256).save(path, "ICO")
    if not saved:
        print(f"could not write {path}", file=sys.stderr)
        return 1
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
