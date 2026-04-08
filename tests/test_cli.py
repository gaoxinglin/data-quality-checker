"""CLI 命令测试 — exit code、JSON 输出、基线功能"""

import json
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from dqc.cli import app

runner = CliRunner()


@pytest.fixture
def clean_csv(tmp_path: Path) -> Path:
    df = pd.DataFrame({"id": range(10), "value": range(10, 20)})
    path = tmp_path / "clean.csv"
    df.to_csv(path, index=False)
    return path


@pytest.fixture
def dirty_csv(tmp_path: Path) -> Path:
    df = pd.DataFrame({
        "id": [1, 2, 2, 3, 4],
        "name": ["a", None, None, "d", "e"],
    })
    path = tmp_path / "dirty.csv"
    df.to_csv(path, index=False)
    return path


@pytest.fixture
def rules_yaml(tmp_path: Path) -> Path:
    path = tmp_path / "rules.yaml"
    path.write_text(
        "columns:\n  id:\n    not_null: true\n    unique: true\nfail_on: error\n",
        encoding="utf-8",
    )
    return path


# ── Exit code 测试 ──


def test_exit_0_clean_data(clean_csv: Path) -> None:
    result = runner.invoke(app, ["check", str(clean_csv)])
    assert result.exit_code == 0


def test_exit_1_with_errors(dirty_csv: Path, rules_yaml: Path) -> None:
    result = runner.invoke(app, ["check", str(dirty_csv), "--config", str(rules_yaml)])
    assert result.exit_code == 1


def test_fail_on_warning(dirty_csv: Path) -> None:
    """--fail-on warning 时，有警告就返回 1"""
    result = runner.invoke(app, [
        "check", str(dirty_csv),
        "--null-threshold", "5",
        "--fail-on", "warning",
    ])
    assert result.exit_code == 1


def test_fail_on_error_no_error(dirty_csv: Path) -> None:
    """默认 --fail-on error，没有 ERROR 级别问题则返回 0"""
    result = runner.invoke(app, [
        "check", str(dirty_csv),
        "--null-threshold", "50",  # 放宽阈值避免 warning
        "--dup-threshold", "50",
    ])
    assert result.exit_code == 0


# ── JSON 输出 ──


def test_json_output(clean_csv: Path) -> None:
    result = runner.invoke(app, ["check", str(clean_csv), "--output", "json"])
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert "source" in data
    assert "columns" in data
    assert "summary" in data


# ── 基线功能 ──


def test_save_and_load_baseline(clean_csv: Path, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, [
        "check", str(clean_csv), "--save-baseline", "test_bl",
    ])
    assert result.exit_code == 0
    assert "基线已保存" in result.output

    # 对比基线
    result2 = runner.invoke(app, [
        "check", str(clean_csv), "--baseline", "test_bl",
    ])
    assert result2.exit_code == 0
    assert "基线" in result2.output


def test_baseline_not_found(clean_csv: Path) -> None:
    result = runner.invoke(app, [
        "check", str(clean_csv), "--baseline", "nonexistent",
    ])
    assert result.exit_code == 0
    assert "不存在" in result.output


# ── 必须指定数据源 ──


def test_no_source_error() -> None:
    result = runner.invoke(app, ["check"])
    assert result.exit_code == 2


# ── compare 命令 ──


def test_compare_command(tmp_path: Path) -> None:
    df_a = pd.DataFrame({"id": [1, 2], "val": [10, 20]})
    df_b = pd.DataFrame({"id": [1, 2, 3], "val": [10, None, 30]})
    path_a = tmp_path / "a.csv"
    path_b = tmp_path / "b.csv"
    df_a.to_csv(path_a, index=False)
    df_b.to_csv(path_b, index=False)

    result = runner.invoke(app, ["compare", str(path_a), str(path_b)])
    assert result.exit_code == 0
    assert "质量对比" in result.output
