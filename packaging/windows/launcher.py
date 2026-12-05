"""Entry point for a bundled Windows build (PyInstaller): the same as running `mickey`."""
import sys

from mickey.cli import main

if __name__ == "__main__":
    sys.exit(main())
