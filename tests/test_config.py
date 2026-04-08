"""配置加载测试"""

from pathlib import Path

import pytest

from dqc.config import CheckConfig, ColumnRule, CrossColumnCheck


def test_default_config() -> None:
    config = CheckConfig.default()
    assert config.null_threshold == 5.0
    assert config.duplicate_threshold == 1.0
    assert config.fail_on == "error"
    assert config.expected_columns is None
    assert config.column_rules == {}
    assert config.cross_column_checks == []


def test_from_yaml(tmp_path: Path) -> None:
    yaml_content = """\
thresholds:
  null_pct: 10.0
  duplicate_pct: 2.5

fail_on: warning

expected_columns:
  - id
  - name

columns:
  id:
    not_null: true
    unique: true
  name:
    allowed_values:
      - Alice
      - Bob
  score:
    min_value: 0
    max_value: 100
    null_threshold: 20.0

cross_column_checks:
  - expr: "score >= 0"
    description: "分数必须非负"
"""
    path = tmp_path / "rules.yaml"
    path.write_text(yaml_content, encoding="utf-8")

    config = CheckConfig.from_yaml(path)
    assert config.null_threshold == 10.0
    assert config.duplicate_threshold == 2.5
    assert config.fail_on == "warning"
    assert config.expected_columns == ["id", "name"]
    assert "id" in config.column_rules
    assert config.column_rules["id"].not_null is True
    assert config.column_rules["id"].unique is True
    assert config.column_rules["name"].allowed_values == ["Alice", "Bob"]
    assert config.column_rules["score"].min_value == 0
    assert config.column_rules["score"].max_value == 100
    assert len(config.cross_column_checks) == 1
    assert config.cross_column_checks[0].expr == "score >= 0"


def test_from_yaml_not_found(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        CheckConfig.from_yaml(tmp_path / "nonexistent.yaml")


def test_from_yaml_empty(tmp_path: Path) -> None:
    path = tmp_path / "empty.yaml"
    path.write_text("", encoding="utf-8")
    config = CheckConfig.from_yaml(path)
    assert config.null_threshold == 5.0  # 使用默认值


def test_get_null_threshold_override() -> None:
    config = CheckConfig(
        null_threshold=5.0,
        column_rules={"special_col": ColumnRule(null_threshold=30.0)},
    )
    assert config.get_null_threshold("special_col") == 30.0
    assert config.get_null_threshold("other_col") == 5.0
