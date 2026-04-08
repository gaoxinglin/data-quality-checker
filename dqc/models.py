"""数据模型：严重级别、检查问题、列报告、质量报告"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from enum import Enum


class Severity(str, Enum):
    """检查问题的严重级别"""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass
class Issue:
    """单条质量问题"""

    message: str
    severity: Severity
    column: str | None = None
    check_type: str = ""

    def to_dict(self) -> dict:
        return {
            "message": self.message,
            "severity": self.severity.value,
            "column": self.column,
            "check_type": self.check_type,
        }


@dataclass
class ColumnReport:
    """单列的质量报告"""

    name: str
    dtype: str
    total_rows: int
    null_count: int
    null_pct: float
    unique_count: int
    unique_pct: float
    # 数值列专属
    mean: float | None = None
    std: float | None = None
    min_val: float | None = None
    max_val: float | None = None
    # 分类列专属
    top_values: list[tuple[str, int]] | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        # top_values 是 list of tuples，asdict 会转成 list of lists
        if self.top_values is not None:
            d["top_values"] = [{"value": v, "count": c} for v, c in self.top_values]
        return d


@dataclass
class QualityReport:
    """完整的数据质量报告"""

    source: str
    total_rows: int
    total_columns: int
    columns: list[ColumnReport] = field(default_factory=list)
    duplicate_rows: int = 0
    duplicate_pct: float = 0.0
    pk_duplicates: dict[str, int] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)

    @property
    def has_issues(self) -> bool:
        return len(self.issues) > 0

    @property
    def has_errors(self) -> bool:
        return any(i.severity == Severity.ERROR for i in self.issues)

    @property
    def has_warnings(self) -> bool:
        return any(i.severity in (Severity.ERROR, Severity.WARNING) for i in self.issues)

    def issues_by_severity(self, severity: Severity) -> list[Issue]:
        return [i for i in self.issues if i.severity == severity]

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "total_rows": self.total_rows,
            "total_columns": self.total_columns,
            "duplicate_rows": self.duplicate_rows,
            "duplicate_pct": self.duplicate_pct,
            "pk_duplicates": self.pk_duplicates,
            "columns": [c.to_dict() for c in self.columns],
            "issues": [i.to_dict() for i in self.issues],
            "summary": {
                "errors": len(self.issues_by_severity(Severity.ERROR)),
                "warnings": len(self.issues_by_severity(Severity.WARNING)),
                "info": len(self.issues_by_severity(Severity.INFO)),
            },
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)
