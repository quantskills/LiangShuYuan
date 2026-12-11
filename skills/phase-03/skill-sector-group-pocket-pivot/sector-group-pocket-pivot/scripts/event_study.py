import sys

from sector_group_pocket_pivot.cli import main

raise SystemExit(main(["event-study", *sys.argv[1:]]))
