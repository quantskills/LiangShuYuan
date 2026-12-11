from __future__ import annotations

import json
from pathlib import Path

import pytest
from sector_group_pocket_pivot import publication
from sector_group_pocket_pivot.errors import PublicationError
from sector_group_pocket_pivot.publication import publish_scan, validate_publication


def _summary() -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "analysis_date": "2026-08-12",
        "rule_version": "v1.0.0",
        "data_version": "panda-data-v1",
        "coverage": {"scanned": 0, "eligible": 0, "rejected": 0, "sector_count": 0},
        "sectors": [],
        "stock_rejections": [],
        "quality_metrics": {
            "scanned": 0,
            "eligible": 0,
            "rejected": 0,
            "corporate_action_mismatches": 0,
        },
        "warnings": [],
        "disclaimer": "仅供研究与教育，不构成投资建议，不承诺收益。",
    }


def test_failed_validation_preserves_latest(tmp_path: Path) -> None:
    latest = tmp_path / "latest"
    latest.mkdir()
    (latest / "sentinel.txt").write_text("old", encoding="utf-8")
    with pytest.raises(PublicationError):
        publish_scan({"sector_summary.json": b"{}"}, tmp_path)
    assert (latest / "sentinel.txt").read_text(encoding="utf-8") == "old"


def test_publish_scan_writes_hash_manifest_and_replaces_latest(tmp_path: Path) -> None:
    artifacts = {
        "sector_summary.json": json.dumps(_summary(), ensure_ascii=False).encode("utf-8"),
        "report.md": "研究报告\n".encode(),
        "quality.json": b'{"validated": true}',
    }
    manifest = publish_scan(artifacts, tmp_path)
    assert manifest["validation_status"] == "pass"
    assert (tmp_path / "latest" / "MANIFEST.json").is_file()
    assert (
        manifest["files"]["sector_summary.json"]["sha256"]
        == validate_publication(tmp_path)["files"]["sector_summary.json"]["sha256"]
    )


def test_hash_mismatch_is_rejected_without_touching_latest(tmp_path: Path) -> None:
    artifacts = {
        "sector_summary.json": json.dumps(_summary(), ensure_ascii=False).encode("utf-8"),
        "report.md": b"report\n",
    }
    publish_scan(artifacts, tmp_path)
    (tmp_path / "latest" / "report.md").write_text("tampered\n", encoding="utf-8")
    with pytest.raises(PublicationError):
        validate_publication(tmp_path)


def test_manifest_must_match_filesystem_and_record_byte_counts(tmp_path: Path) -> None:
    publish_scan(
        {"sector_summary.json": json.dumps(_summary()).encode(), "report.md": b"report\n"}, tmp_path
    )
    latest = tmp_path / "latest"
    (latest / "unrecorded.txt").write_text("extra", encoding="utf-8")
    with pytest.raises(PublicationError, match="artifact set"):
        validate_publication(tmp_path)

    (latest / "unrecorded.txt").unlink()
    manifest_path = latest / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"]["report.md"]["bytes"] += 1
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(PublicationError, match="byte size"):
        validate_publication(tmp_path)


def test_publish_fsyncs_output_directory_after_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fsynced: list[Path] = []
    monkeypatch.setattr(publication, "_fsync_directory", fsynced.append)
    publish_scan(
        {"sector_summary.json": json.dumps(_summary()).encode(), "report.md": b"report\n"}, tmp_path
    )
    assert fsynced == [tmp_path]
