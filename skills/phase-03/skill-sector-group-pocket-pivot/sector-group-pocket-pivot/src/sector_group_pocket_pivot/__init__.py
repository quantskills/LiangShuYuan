from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("sector-group-pocket-pivot")
except PackageNotFoundError:
    __version__ = "0+unknown"

__all__ = ["__version__"]
