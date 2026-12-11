import json
from pathlib import Path

import pytest
import yaml


@pytest.fixture()
def repo_root() -> Path:
    return Path(__file__).parents[3]


@pytest.fixture()
def skill_frontmatter(repo_root: Path) -> dict:
    text = (repo_root / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\n")
    _, raw, _ = text.split("---", 2)
    return yaml.safe_load(raw)


def test_required_root_files_exist(repo_root: Path) -> None:
    required = {
        "SKILL.md",
        "README.md",
        "README.en.md",
        "AGENTS.md",
        "CLAUDE.md",
        "HERMES.md",
        "OPENCLAW.md",
        "skill.json",
        "LICENSE",
    }
    assert required <= {p.name for p in repo_root.iterdir()}


def test_skill_metadata_declares_community_identity(skill_frontmatter) -> None:
    assert skill_frontmatter["name"] == "skill-market-moving-average-width-scanning"
    assert skill_frontmatter["license"] == "GPL-3.0-only"
    assert skill_frontmatter["metadata"]["organization"] == "QuantSkills"
    assert skill_frontmatter["metadata"]["project_type"] == "skill"


def test_production_tree_is_committed_as_a_manifest_only_safe_map(repo_root: Path) -> None:
    production = repo_root / "market-moving-average-width-scanning-production"
    assert (production / "MANIFEST.json").is_file()
    manifest = json.loads((production / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["output_mode"] == "manifest"
    assert manifest["validation_status"] == "pass"
    assert manifest["files"] == {}
    assert manifest["benchmark_symbols"] == [
        "000985.CSI", "000300.SH", "000905.SH", "399006.SZ", "000688.SH"
    ]
    assert (production / "latest/.gitkeep").is_file()
    assert (production / "history/.gitkeep").is_file()
    assert (production / "validation/.gitkeep").is_file()
    forbidden = {".parquet", ".feather", ".jsonl"}
    committed = {path.suffix for path in production.rglob("*") if path.is_file()}
    assert not forbidden.intersection(committed)
    assert {path.name for path in (production / "validation").iterdir()} <= {
        ".gitkeep", "ANALYSIS_REPORT.md", "manual_sample.csv", "sampled_checks.csv"
    }


def test_canonical_benchmark_mapping_is_consistent_across_contract_surfaces(repo_root: Path) -> None:
    canonical = ["000985.CSI", "000300.SH", "000905.SH", "399006.SZ", "000688.SH"]
    config = (repo_root / "market-moving-average-width-scanning/config/defaults.yml").read_text(encoding="utf-8")
    example = json.loads((repo_root / "market-moving-average-width-scanning-production/MANIFEST.example.json").read_text(encoding="utf-8"))
    assert all(symbol in config for symbol in canonical)
    assert example["benchmark_symbols"] == canonical
    assert "000001.SH" not in (repo_root / "SKILL.md").read_text(encoding="utf-8")
    assert "000001.SH" not in (repo_root / "README.en.md").read_text(encoding="utf-8")


def test_committed_validation_evidence_is_explicitly_synthetic_or_offline(repo_root: Path) -> None:
    report = repo_root / "market-moving-average-width-scanning-production/validation/ANALYSIS_REPORT.md"
    assert report.is_file()
    text = report.read_text(encoding="utf-8")
    assert "synthetic" in text.lower()
    assert "offline" in text.lower()
    assert "PandaData" not in text
    assert "/private/" not in text and "/tmp/" not in text


def test_validation_report_traces_committed_manual_sample(repo_root: Path) -> None:
    validation = repo_root / "market-moving-average-width-scanning-production/validation"
    report = (validation / "ANALYSIS_REPORT.md").read_text(encoding="utf-8")
    sample = validation / "manual_sample.csv"

    assert sample.is_file()
    assert "- Sample: `market-moving-average-width-scanning-production/validation/manual_sample.csv`" in report
    assert "offline-synthetic-manual-sample.csv" not in report
