"""`python -m brillq_patch` runs the same command line tool as `brillq-patch`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
