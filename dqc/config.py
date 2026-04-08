"""YAML 规则配置加载"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class ColumnRule:
    """单列的检查规则"""

    not_null: bool = False
    unique: bool = False
    min_value: float | None = None
    max_value: float | None = None
    allowed_values: list[str] | None = None
    expected_dtype: str | None = None
    null_threshold: float | None = None  # 覆盖全局阈值

    @classmethod
    def from_dict(cls, d: dict) -> ColumnRule:
        return cls(
            not_null=d.get("not_null", False),
            unique=d.get("unique", False),
            min_value=d.get("min_value"),
            max_value=d.get("max_value"),
            allowed_values=d.get("allowed_values"),
            expected_dtype=d.get("expected_dtype"),
            null_threshold=d.get("null_threshold"),
        )


@dataclass
class CrossColumnCheck:
    """跨列检查规则（DuckDB SQL 表达式）"""

    expr: str
    description: str

    @classmethod
    def from_dict(cls, d: dict) -> CrossColumnCheck:
        return cls(expr=d["expr"], description=d.get("description", d["expr"]))


@dataclass
class CheckConfig:
    """完整的检查配置"""

    null_threshold: float = 5.0
    duplicate_threshold: float = 1.0
    fail_on: str = "error"  # error | warning | info
    expected_columns: list[str] | None = None
    column_rules: dict[str, ColumnRule] = field(default_factory=dict)
    cross_column_checks: list[CrossColumnCheck] = field(default_factory=list)

    @classmethod
    def default(cls) -> CheckConfig:
        return cls()

    @classmethod
    def from_yaml(cls, path: str | Path) -> CheckConfig:
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"配置文件不存在: {path}")

        with open(path, encoding="utf-8") as f:
            raw = yaml.safe_load(f)

        if not raw:
            return cls.default()

        thresholds = raw.get("thresholds", {})
        columns_raw = raw.get("columns", {})
        cross_raw = raw.get("cross_column_checks", [])

        column_rules = {
            name: ColumnRule.from_dict(rule) for name, rule in columns_raw.items()
        }
        cross_checks = [CrossColumnCheck.from_dict(c) for c in cross_raw]

        return cls(
            null_threshold=thresholds.get("null_pct", 5.0),
            duplicate_threshold=thresholds.get("duplicate_pct", 1.0),
            fail_on=raw.get("fail_on", "error"),
            expected_columns=raw.get("expected_columns"),
            column_rules=column_rules,
            cross_column_checks=cross_checks,
        )

    def get_null_threshold(self, column: str) -> float:
        """获取列的空值阈值（列级覆盖 > 全局）"""
        rule = self.column_rules.get(column)
        if rule and rule.null_threshold is not None:
            return rule.null_threshold
        return self.null_threshold
