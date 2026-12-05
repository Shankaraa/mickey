"""File helpers shared by the stores."""

from __future__ import annotations

import os
import sys
import time


def replace_file(src, dst, attempts: int = 40, delay: float = 0.01) -> None:
    """os.replace that survives Windows, where replacing a file another thread or a scanner has open for a moment
    raises PermissionError. POSIX never needs the retry."""
    if sys.platform != "win32":
        os.replace(src, dst)
        return
    for i in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(delay)
