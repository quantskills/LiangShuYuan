#!/usr/bin/env python3
"""Build distributable archives from the skill's explicit release file list."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import re
import tarfile
import tempfile
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
NAME = "kelly-position-sizing"
FILES = (
    ".gitignore", "LICENSE", "README.md", "SKILL.md",
    "assets/config.research.yaml", "assets/schema/config.schema.json",
    "references/data-contract.md", "references/evaluation.md", "references/intake.md",
    "references/math-model.md", "references/quantstudio.md",
    "scripts/audit_data.py", "scripts/make_dist.py", "scripts/make_dist.sh", "scripts/quote_size.py",
    "scripts/panda_contest.py", "scripts/quantstudio_research.mjs", "scripts/quantstudio_research.py",
    "scripts/requirements-dev.txt", "scripts/requirements.txt", "scripts/run.py",
    "scripts/verify.py", "scripts/verify.sh",
    "scripts/sizing/__init__.py", "scripts/sizing/checks.py", "scripts/sizing/engine.py",
    "scripts/sizing/estimator.py", "scripts/sizing/markdown.py", "scripts/sizing/matching.py",
    "scripts/sizing/models.py", "scripts/sizing/report.py", "scripts/sizing/risk.py",
    "scripts/sizing/robustness.py", "scripts/sizing/sample_policy.py", "scripts/sizing/sizer.py",
    "scripts/tests/fixtures/__init__.py", "scripts/tests/fixtures/builder.py",
    "scripts/tests/test_math.py", "scripts/tests/test_pipeline.py", "scripts/tests/test_properties.py",
)


def release_files():
    files = sorted(FILES)
    for rel in files:
        path = ROOT / rel
        if not path.is_file() or path.resolve() != path:
            raise ValueError(f"Missing release file or symbolic link: {rel}")
    return files


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(outdir):
    files = release_files()
    manifest = (ROOT / "SKILL.md").read_text(encoding="utf-8").split("---", 2)[1]
    version = re.search(r'^  version: "([0-9]+.[0-9]+.[0-9]+)"$', manifest, re.M)
    if version is None:
        raise ValueError("Expected version in SKILL.md")
    stem = f"{NAME}-{version.group(1)}"
    outdir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=outdir, prefix="build-") as scratch:
        staging = Path(scratch)
        zip_path = staging / f"{stem}.zip"
        tar_path = staging / f"{stem}.tar.gz"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for rel in files:
                entry = zipfile.ZipInfo(f"{NAME}/{rel}")
                entry.create_system = 3
                entry.external_attr = (0o100755 if rel.endswith(".sh") else 0o100644) << 16
                z.writestr(entry, (ROOT / rel).read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
        with tar_path.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode="w|") as tar:
                for rel in files:
                    path = ROOT / rel
                    entry = tarfile.TarInfo(f"{NAME}/{rel}")
                    entry.size = path.stat().st_size
                    entry.mode = 0o755 if rel.endswith(".sh") else 0o644
                    with path.open("rb") as stream:
                        tar.addfile(entry, stream)
        for path in (zip_path, tar_path):
            destination = outdir / path.name
            path.replace(destination)
            print(f"{sha256(destination)}  {destination}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("outdir", type=Path, nargs="?", default=Path("dist"))
    options = parser.parse_args()
    build(options.outdir.resolve())
