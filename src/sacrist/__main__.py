"""Lets `python -m sacrist` run the command line."""

import sys

from sacrist import cli

if __name__ == "__main__":
    sys.exit(cli.main())
