import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]


def test_required_runtime_and_skill_files_exist() -> None:
    required = [
        "SKILL.md",
        "README.md",
        "README.en.md",
        "AGENTS.md",
        "CLAUDE.md",
        "HERMES.md",
        "OPENCLAW.md",
        "skill.json",
        "LICENSE",
        "sector-group-pocket-pivot/SKILL.md",
    ]
    assert all((ROOT / item).is_file() for item in required)


def test_skill_metadata_is_community_compliant() -> None:
    text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(text.split("---", 2)[1])
    manifest = json.loads((ROOT / "skill.json").read_text(encoding="utf-8"))
    assert frontmatter["name"] == "skill-sector-group-pocket-pivot"
    assert frontmatter["metadata"]["organization"] == "QuantSkills"
    assert frontmatter["metadata"]["repository"] == "skill-sector-group-pocket-pivot"
    assert frontmatter["metadata"]["recommended_repository"] == "skill-sector-group-pocket-pivot"
    assert frontmatter["metadata"]["maintainer"] == "Community-maintained by this repository"
    assert "Gil Morales and Chris Kacher" in text
    assert "adaptation" in text.lower()
    assert "not an official endorsement" in text.lower()
    assert manifest["type"] == "skill"
    assert manifest["organization"] == "QuantSkills"
    assert manifest["recommended_repository"] == "skill-sector-group-pocket-pivot"
    assert manifest["current_repository"] == "skill-sector-group-pocket-pivot"
    assert manifest["maintainer"] == "Community-maintained by this repository"
    assert "Gil Morales and Chris Kacher" in manifest["rule_attribution"]
    assert "adapted" in manifest["rule_attribution"].lower()
    assert "not investment advice" in text.lower()
