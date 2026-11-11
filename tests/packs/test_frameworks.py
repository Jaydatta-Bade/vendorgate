from pathlib import Path

import pytest

from vendorgate.domain import AIRiskLevel, Framework
from vendorgate.packs import PackLoadError, load_framework_pack

VALID_PACK = """
framework: nist_ai_rmf
name: Test pack
version: "0.1"
source_title: Test source
source_url: https://example.org/framework
criteria:
  - id: govern-one
    reference: GOVERN 1
    title: A criterion
    description: Something to check.
    category: ai_accountability
    severity_if_unmet: low
"""


def write_pack(data_dir: Path, name: str, content: str) -> None:
    (data_dir / "frameworks").mkdir(exist_ok=True)
    (data_dir / "frameworks" / f"{name}.yaml").write_text(content, encoding="utf-8")


@pytest.mark.parametrize("framework", list(Framework))
def test_shipped_pack_loads_for_every_framework(framework: Framework) -> None:
    pack = load_framework_pack(framework)

    assert pack.framework is framework
    assert pack.criteria


def test_eu_pack_classifies_prohibited_and_high_risk_uses() -> None:
    levels = {c.ai_risk_level for c in load_framework_pack(Framework.EU_AI_ACT).criteria}

    assert {AIRiskLevel.PROHIBITED, AIRiskLevel.HIGH} <= levels


def test_loads_pack_from_custom_data_dir(tmp_path: Path) -> None:
    write_pack(tmp_path, "nist_ai_rmf", VALID_PACK)

    pack = load_framework_pack(Framework.NIST_AI_RMF, data_dir=tmp_path)

    assert pack.criteria[0].id == "govern-one"


def test_rejects_file_describing_another_framework(tmp_path: Path) -> None:
    write_pack(tmp_path, "iso_42001", VALID_PACK)

    with pytest.raises(PackLoadError, match="describes nist_ai_rmf, expected iso_42001"):
        load_framework_pack(Framework.ISO_42001, data_dir=tmp_path)


def test_rejects_duplicate_criterion_ids(tmp_path: Path) -> None:
    criterion = VALID_PACK.split("criteria:\n")[1]
    write_pack(tmp_path, "nist_ai_rmf", VALID_PACK + criterion)

    with pytest.raises(PackLoadError, match=r"duplicate criterion ids: \['govern-one'\]"):
        load_framework_pack(Framework.NIST_AI_RMF, data_dir=tmp_path)


def test_only_eu_criteria_set_a_risk_level(tmp_path: Path) -> None:
    write_pack(tmp_path, "nist_ai_rmf", VALID_PACK + "    ai_risk_level: high\n")

    with pytest.raises(PackLoadError, match="only EU AI Act criteria"):
        load_framework_pack(Framework.NIST_AI_RMF, data_dir=tmp_path)


def test_missing_pack_names_the_file(tmp_path: Path) -> None:
    with pytest.raises(PackLoadError, match=r"eu_ai_act\.yaml: file not found"):
        load_framework_pack(Framework.EU_AI_ACT, data_dir=tmp_path)


def test_malformed_yaml_names_the_file(tmp_path: Path) -> None:
    write_pack(tmp_path, "nist_ai_rmf", "framework: [unclosed")

    with pytest.raises(PackLoadError, match=r"nist_ai_rmf\.yaml: invalid YAML"):
        load_framework_pack(Framework.NIST_AI_RMF, data_dir=tmp_path)


def test_non_mapping_yaml_is_rejected(tmp_path: Path) -> None:
    write_pack(tmp_path, "nist_ai_rmf", "- just\n- a list\n")

    with pytest.raises(PackLoadError, match="expected a YAML mapping, got list"):
        load_framework_pack(Framework.NIST_AI_RMF, data_dir=tmp_path)
