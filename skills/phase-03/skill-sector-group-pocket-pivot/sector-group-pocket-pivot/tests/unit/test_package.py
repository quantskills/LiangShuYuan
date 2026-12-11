from importlib.metadata import version

import sector_group_pocket_pivot as package


def test_package_exports_version() -> None:
    assert package.__version__ == version("sector-group-pocket-pivot")
