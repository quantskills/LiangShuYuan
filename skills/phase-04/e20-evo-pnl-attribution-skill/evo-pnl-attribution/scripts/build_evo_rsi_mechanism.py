"""Create a self-contained EVO entry from the reviewed workflow and v0.9.2 helpers."""
import ast
from pathlib import Path
import sys

SCRIPTS = Path(__file__).resolve().parent
HELPERS = SCRIPTS / "task2_evo_parameter_iteration_v092.py"
MECHANISM = SCRIPTS / "task2_evo_rsi_mechanism_v093.py"
SUPPORT_CONSTANTS = {"BASE_RECEIPT", "CELL", "CHANGE_PREFIX", "LAST_DAY", "WHEEL"}


def main():
    source = MECHANISM.read_text()
    dependency, = [n for n in ast.parse(source).body if isinstance(n, ast.ImportFrom) and n.module == HELPERS.stem]
    keep = SUPPORT_CONSTANTS | {n.name for n in dependency.names}
    old = HELPERS.read_text()
    blocks = [
        ast.get_source_segment(old, node)
        for node in ast.parse(old).body
        if (isinstance(node, ast.FunctionDef) and node.name in keep)
        or (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id in keep)
    ]
    if len(blocks) != len(keep):
        raise ValueError("Incomplete support dependency")
    lines = source.splitlines(keepends=True)
    bundled = ("".join(lines[:dependency.lineno - 1]) +
               "from datetime import date\nimport json\nfrom string import Formatter\n\n" +
               "\n\n".join(blocks) + "\n" + "".join(lines[dependency.end_lineno:]))
    ast.parse(bundled)
    Path(sys.argv[1]).write_text(bundled)


if __name__ == "__main__":
    main()
