import sys

from sector_group_pocket_pivot.cli import main

raise SystemExit(main(["validate", *sys.argv[1:]]))
