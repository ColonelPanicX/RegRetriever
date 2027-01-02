"""PyInstaller runtime hook (Linux): give the programs we start their own libraries.

A frozen program runs with LD_LIBRARY_PATH pointing at its bundled libraries. Chrome, Edge
and the file manager would inherit it and load the wrong ones, so put the user's own value
back. This program itself is not affected: its loader read the variable when it started.
"""

import os
import sys

if sys.platform.startswith("linux"):
    original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
    if original is not None:
        os.environ["LD_LIBRARY_PATH"] = original
    else:
        os.environ.pop("LD_LIBRARY_PATH", None)
