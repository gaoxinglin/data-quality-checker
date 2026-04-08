"""核心检查引擎测试 — 覆盖所有检查维度"""

from pathlib import Path

import pandas as pd
import pytest

from dqc.checker import check_quality
from dqc.config import CheckConfig, ColumnRule, CrossColumnCheck
from dqc.models import Severity


# ── Fixtures ──


@pytest.fixture
def sample_csv(tmp_path: Path) -> Path:
    df = pd.DataFrame(
        {
            "id": [1, 2, 3, 4, 5],
            "name": ["Alice", "Bob", None, "Dave", "Eve"],
            "score": [90.5, 85.0, None, 72.3, 90.5],
        }
    )
    path = tmp_path / "test.csv"
    df.to_csv(path, index=False)
    return path


@pytest.fixture
def duplicated_csv(tmp_path: Path) -> Path:
    df = pd.DataFrame(
        {
            "id": [1, 2, 2, 3, 3],
            "value": ["a", "b", "b", "c", "c"],
        }
    )
    path = tmp_path / "dup.csv"
    df.to_csv(path, index=False)
    return path


@pytest.fixture
def orders_csv(tmp_path: Path) -> Path:
    path = tmp_path / "orders.csv"
    path.write_text(
        "order_id,customer_id,product,quantity,price,order_date,status\n"
        "1001,C001,Laptop,1,999.99,2024-01-15,completed\n"
        "1002,C002,Mouse,2,29.99,2024-01-16,completed\n"
        "1003,,Keyboard,1,,2024-01-16,pending\n"
        "1004,C003,Monitor,1,349.99,2024-01-17,completed\n"
        "1002,C002,Mouse,2,29.99,2024-01-16,completed\n",
        encoding="utf-8",
    )
    return path


# ── 基本功能测试 ──


def test_csv_basic(sample_csv: Path) -> None:
    report = check_quality(sample_csv)
    assert report.total_rows == 5
    assert report.total_columns == 3


def test_parquet(tmp_path: Path) -> None:
    df = pd.DataFrame({"x": [1, 2, 3], "y": ["a", "b", "c"]})
    path = tmp_path / "test.parquet"
    df.to_parquet(path)
    report = check_quality(path)
    assert report.total_rows == 3
    assert report.total_columns == 2


def test_unsupported_format(tmp_path: Path) -> None:
    path = tmp_path / "test.xlsx"
    path.touch()
    with pytest.raises(ValueError, match="不支持"):
        check_quality(path)


def test_dataframe_input() -> None:
    """支持直接传入 DataFrame"""
    df = pd.DataFrame({"a": [1, 2, None], "b": ["x", "y", "z"]})
    report = check_quality(df)
    assert report.total_rows == 3
    assert report.source == "DataFrame"


# ── 空值检测 ──


def test_null_detection(sample_csv: Path) -> None:
    report = check_quality(sample_csv)
    name_col = next(c for c in report.columns if c.name == "name")
    assert name_col.null_count == 1
    assert name_col.null_pct == 20.0


def test_null_threshold_warning(sample_csv: Path) -> None:
    config = CheckConfig(null_threshold=5.0)
    report = check_quality(sample_csv, config=config)
    null_issues = [i for i in report.issues if i.check_type == "null_threshold"]
    assert len(null_issues) > 0
    assert all(i.severity == Severity.WARNING for i in null_issues)


# ── 重复行检测 ──


def test_duplicate_detection(duplicated_csv: Path) -> None:
    report = check_quality(duplicated_csv)
    assert report.duplicate_rows == 2
    assert report.duplicate_pct == 40.0


def test_duplicate_threshold_warning(duplicated_csv: Path) -> None:
    config = CheckConfig(duplicate_threshold=1.0)
    report = check_quality(duplicated_csv, config=config)
    dup_issues = [i for i in report.issues if i.check_type == "duplicate_rows"]
    assert len(dup_issues) == 1


# ── 主键检查 ──


def test_primary_key_duplicate(duplicated_csv: Path) -> None:
    report = check_quality(duplicated_csv, primary_keys=["id"])
    assert report.pk_duplicates["id"] == 2
    pk_issues = [i for i in report.issues if i.check_type == "pk_duplicate"]
    assert len(pk_issues) == 1
    assert pk_issues[0].severity == Severity.ERROR


def test_missing_primary_key(sample_csv: Path) -> None:
    report = check_quality(sample_csv, primary_keys=["nonexistent"])
    assert any(i.check_type == "pk_missing" for i in report.issues)


# ── 空文件 ──


def test_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "empty.csv"
    pd.DataFrame({"a": [], "b": []}).to_csv(path, index=False)
    report = check_quality(path)
    assert report.total_rows == 0
    assert any(i.check_type == "empty_data" for i in report.issues)


# ── 无问题文件 ──


def test_clean_data(tmp_path: Path) -> None:
    df = pd.DataFrame({"id": range(10), "value": range(10, 20)})
    path = tmp_path / "clean.csv"
    df.to_csv(path, index=False)
    report = check_quality(path)
    assert not report.has_issues


# ── Schema 验证 ──


def test_schema_missing_columns(sample_csv: Path) -> None:
    config = CheckConfig(expected_columns=["id", "name", "score", "missing_col"])
    report = check_quality(sample_csv, config=config)
    schema_issues = [i for i in report.issues if i.check_type == "schema_missing_columns"]
    assert len(schema_issues) == 1
    assert schema_issues[0].severity == Severity.ERROR
    assert "missing_col" in schema_issues[0].message


def test_schema_extra_columns(sample_csv: Path) -> None:
    config = CheckConfig(expected_columns=["id", "name"])
    report = check_quality(sample_csv, config=config)
    extra_issues = [i for i in report.issues if i.check_type == "schema_extra_columns"]
    assert len(extra_issues) == 1
    assert extra_issues[0].severity == Severity.WARNING


# ── 列级规则 ──


def test_not_null_rule(sample_csv: Path) -> None:
    config = CheckConfig(
        column_rules={"name": ColumnRule(not_null=True)}
    )
    report = check_quality(sample_csv, config=config)
    nn_issues = [i for i in report.issues if i.check_type == "not_null"]
    assert len(nn_issues) == 1
    assert nn_issues[0].severity == Severity.ERROR


def test_unique_rule(duplicated_csv: Path) -> None:
    config = CheckConfig(
        column_rules={"id": ColumnRule(unique=True)}
    )
    report = check_quality(duplicated_csv, config=config)
    uniq_issues = [i for i in report.issues if i.check_type == "unique"]
    assert len(uniq_issues) == 1


def test_value_range_rule(tmp_path: Path) -> None:
    df = pd.DataFrame({"price": [10, 50, 200, -5, 99999]})
    path = tmp_path / "prices.csv"
    df.to_csv(path, index=False)
    config = CheckConfig(
        column_rules={"price": ColumnRule(min_value=0, max_value=10000)}
    )
    report = check_quality(path, config=config)
    range_issues = [i for i in report.issues if i.check_type == "value_range"]
    assert len(range_issues) == 1
    assert "2" in range_issues[0].message  # -5 and 99999


def test_allowed_values_rule(tmp_path: Path) -> None:
    df = pd.DataFrame({"status": ["active", "inactive", "deleted", "UNKNOWN"]})
    path = tmp_path / "status.csv"
    df.to_csv(path, index=False)
    config = CheckConfig(
        column_rules={"status": ColumnRule(allowed_values=["active", "inactive", "deleted"])}
    )
    report = check_quality(path, config=config)
    av_issues = [i for i in report.issues if i.check_type == "allowed_values"]
    assert len(av_issues) == 1
    assert "UNKNOWN" in av_issues[0].message


# ── 跨列检查 ──


def test_cross_column_check(tmp_path: Path) -> None:
    df = pd.DataFrame({
        "start_date": ["2024-01-01", "2024-02-01", "2024-03-01"],
        "end_date": ["2024-01-15", "2024-01-15", "2024-03-15"],
    })
    path = tmp_path / "dates.csv"
    df.to_csv(path, index=False)
    config = CheckConfig(
        cross_column_checks=[
            CrossColumnCheck(
                expr="end_date >= start_date",
                description="结束日期必须晚于开始日期",
            )
        ]
    )
    report = check_quality(path, config=config)
    cross_issues = [i for i in report.issues if i.check_type == "cross_column"]
    assert len(cross_issues) == 1
    assert "1" in cross_issues[0].message  # 1 row violates


def test_cross_column_invalid_expr(tmp_path: Path) -> None:
    df = pd.DataFrame({"a": [1, 2]})
    path = tmp_path / "simple.csv"
    df.to_csv(path, index=False)
    config = CheckConfig(
        cross_column_checks=[
            CrossColumnCheck(expr="nonexistent_col > 0", description="bad check")
        ]
    )
    report = check_quality(path, config=config)
    err_issues = [i for i in report.issues if i.check_type == "cross_column_error"]
    assert len(err_issues) == 1


# ── CSV 编码/分隔符 ──


def test_custom_delimiter(tmp_path: Path) -> None:
    path = tmp_path / "pipe.csv"
    path.write_text("id|name|value\n1|Alice|100\n2|Bob|200\n", encoding="utf-8")
    report = check_quality(path, delimiter="|")
    assert report.total_rows == 2
    assert report.total_columns == 3


def test_non_utf8_encoding(tmp_path: Path) -> None:
    path = tmp_path / "gbk.csv"
    path.write_bytes("id,名字\n1,张三\n2,李四\n".encode("gbk"))
    report = check_quality(path, encoding="gbk")
    assert report.total_rows == 2


# ── JSON 输出 ──


def test_report_to_json(sample_csv: Path) -> None:
    report = check_quality(sample_csv)
    j = report.to_json()
    import json
    data = json.loads(j)
    assert "source" in data
    assert "columns" in data
    assert "issues" in data
    assert "summary" in data
    assert isinstance(data["summary"]["errors"], int)


# ── 严重级别 ──


def test_severity_levels(sample_csv: Path) -> None:
    config = CheckConfig(
        column_rules={"name": ColumnRule(not_null=True)},
        null_threshold=5.0,
    )
    report = check_quality(sample_csv, config=config)
    errors = report.issues_by_severity(Severity.ERROR)
    warnings = report.issues_by_severity(Severity.WARNING)
    # not_null violation → ERROR, null_threshold → WARNING
    assert any(i.check_type == "not_null" for i in errors)
    assert any(i.check_type == "null_threshold" for i in warnings)


def test_has_errors_vs_has_warnings(tmp_path: Path) -> None:
    df = pd.DataFrame({"a": [1, None, 3]})  # 33% null
    path = tmp_path / "t.csv"
    df.to_csv(path, index=False)

    # Only warning (null threshold), no error
    config = CheckConfig(null_threshold=5.0)
    report = check_quality(path, config=config)
    assert report.has_warnings
    assert not report.has_errors

    # Add not_null rule → error
    config2 = CheckConfig(null_threshold=5.0, column_rules={"a": ColumnRule(not_null=True)})
    report2 = check_quality(path, config=config2)
    assert report2.has_errors


# ── 大文件冒烟测试 ──


def test_large_file_performance(tmp_path: Path) -> None:
    """10 万行文件应能在合理时间内完成（验证 DuckDB 引擎无 OOM）"""
    import time

    n = 100_000
    df = pd.DataFrame({
        "id": range(n),
        "category": [f"cat_{i % 100}" for i in range(n)],
        "value": [float(i) * 0.1 for i in range(n)],
        "nullable": [None if i % 7 == 0 else f"v{i}" for i in range(n)],
    })
    path = tmp_path / "large.parquet"
    df.to_parquet(path)

    start = time.time()
    report = check_quality(path)
    elapsed = time.time() - start

    assert report.total_rows == n
    assert elapsed < 30  # 应该远小于 30 秒


# ── SQL 查询输入 ──


def test_sql_input(sample_csv: Path) -> None:
    escaped = str(sample_csv).replace("'", "''")
    report = check_quality(
        source="",
        sql=f"SELECT * FROM read_csv('{escaped}', auto_detect=true)",
    )
    assert report.total_rows == 5


# ── compare 命令测试 ──


def test_compare_reports(tmp_path: Path) -> None:
    """两份报告的 to_dict 可用于对比"""
    df_a = pd.DataFrame({"id": [1, 2, 3], "value": [10, 20, 30]})
    df_b = pd.DataFrame({"id": [1, 2, 3, 4], "value": [10, 20, None, 40]})
    path_a = tmp_path / "a.csv"
    path_b = tmp_path / "b.csv"
    df_a.to_csv(path_a, index=False)
    df_b.to_csv(path_b, index=False)

    report_a = check_quality(path_a)
    report_b = check_quality(path_b)

    assert report_a.total_rows == 3
    assert report_b.total_rows == 4
    assert report_b.duplicate_rows >= 0

    # b 有空值，a 没有
    b_value = next(c for c in report_b.columns if c.name == "value")
    a_value = next(c for c in report_a.columns if c.name == "value")
    assert b_value.null_count > a_value.null_count
