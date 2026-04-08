"""核心数据质量检查引擎 — 基于 DuckDB，支持大文件"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from .config import CheckConfig
from .models import ColumnReport, Issue, QualityReport, Severity

# DuckDB 数值类型前缀
_NUMERIC_PREFIXES = (
    "TINYINT", "SMALLINT", "INTEGER", "BIGINT", "INT",
    "HUGEINT", "FLOAT", "DOUBLE", "DECIMAL", "NUMERIC", "REAL",
)


def _is_numeric_type(dtype: str) -> bool:
    upper = dtype.upper().strip()
    return any(upper.startswith(p) for p in _NUMERIC_PREFIXES)


def _source_expr(
    path: str | Path,
    encoding: str | None = None,
    delimiter: str | None = None,
) -> str:
    """构建 DuckDB 可识别的数据源表达式"""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"文件不存在: {path}")

    suffix = path.suffix.lower()
    escaped = str(path).replace("'", "''")

    if suffix == ".csv":
        opts = ["auto_detect=true"]
        if delimiter:
            opts.append(f"delim='{delimiter}'")
        if encoding:
            # DuckDB 不直接支持 encoding 参数，非 UTF-8 文件走 pandas 回退
            pass
        return f"read_csv('{escaped}', {', '.join(opts)})"
    elif suffix in (".parquet", ".pq"):
        return f"read_parquet('{escaped}')"
    elif suffix == ".json":
        return f"read_json_auto('{escaped}')"
    else:
        raise ValueError(f"不支持的文件格式: {suffix}（支持 .csv, .parquet, .json）")


def _register_source(
    con: duckdb.DuckDBPyConnection,
    source: str | Path | pd.DataFrame,
    sql: str | None = None,
    encoding: str | None = None,
    delimiter: str | None = None,
) -> tuple[str, str]:
    """
    将数据源注册为 DuckDB 临时视图 __source，返回 ("__source", source_label)。

    支持：文件路径、DataFrame、SQL 查询。
    非 UTF-8 编码的 CSV 自动回退到 pandas 读取。
    统一创建视图，避免 DESCRIBE read_csv(...) 语法问题。
    """
    if sql is not None:
        con.sql(f"CREATE OR REPLACE TEMP VIEW __source AS ({sql})")
        return "__source", f"SQL: {sql[:80]}..."

    if isinstance(source, pd.DataFrame):
        con.register("__df", source)
        con.sql("CREATE OR REPLACE TEMP VIEW __source AS SELECT * FROM __df")
        return "__source", "DataFrame"

    path = Path(source)
    suffix = path.suffix.lower()

    # 非 UTF-8 CSV 回退到 pandas
    if suffix == ".csv" and encoding and encoding.lower() not in ("utf-8", "utf8"):
        df = pd.read_csv(path, encoding=encoding, sep=delimiter or ",")
        con.register("__df", df)
        con.sql("CREATE OR REPLACE TEMP VIEW __source AS SELECT * FROM __df")
        return "__source", str(path)

    expr = _source_expr(path, encoding=encoding, delimiter=delimiter)
    con.sql(f"CREATE OR REPLACE TEMP VIEW __source AS SELECT * FROM {expr}")
    return "__source", str(path)


def _get_schema(
    con: duckdb.DuckDBPyConnection, source_expr: str
) -> list[tuple[str, str]]:
    """获取列名和类型列表"""
    rows = con.sql(f"DESCRIBE {source_expr}").fetchall()
    return [(row[0], row[1]) for row in rows]


def _get_column_stats(
    con: duckdb.DuckDBPyConnection,
    source_expr: str,
    col_name: str,
    col_type: str,
    total_rows: int,
) -> ColumnReport:
    """通过 SQL 获取单列统计信息（不加载全量数据到内存）"""
    safe = f'"{col_name}"'
    is_numeric = _is_numeric_type(col_type)

    if is_numeric:
        row = con.sql(f"""
            SELECT
                COUNT(*) - COUNT({safe}) AS null_count,
                COUNT(DISTINCT {safe}) AS unique_count,
                AVG(CAST({safe} AS DOUBLE)) AS mean_val,
                STDDEV(CAST({safe} AS DOUBLE)) AS std_val,
                MIN({safe}) AS min_val,
                MAX({safe}) AS max_val
            FROM {source_expr}
        """).fetchone()
        null_count, unique_count, mean_val, std_val, min_val, max_val = row
        top_values = None
    else:
        row = con.sql(f"""
            SELECT
                COUNT(*) - COUNT({safe}) AS null_count,
                COUNT(DISTINCT {safe}) AS unique_count
            FROM {source_expr}
        """).fetchone()
        null_count, unique_count = row
        mean_val = std_val = min_val = max_val = None

        # Top 5 值分布
        top_rows = con.sql(f"""
            SELECT CAST({safe} AS VARCHAR) AS val, COUNT(*) AS cnt
            FROM {source_expr}
            WHERE {safe} IS NOT NULL
            GROUP BY {safe}
            ORDER BY cnt DESC
            LIMIT 5
        """).fetchall()
        top_values = [(str(r[0]), int(r[1])) for r in top_rows]

    null_pct = round(null_count / total_rows * 100, 2) if total_rows > 0 else 0.0

    return ColumnReport(
        name=col_name,
        dtype=col_type,
        total_rows=total_rows,
        null_count=int(null_count),
        null_pct=null_pct,
        unique_count=int(unique_count),
        unique_pct=round(unique_count / total_rows * 100, 2) if total_rows > 0 else 0.0,
        mean=round(float(mean_val), 4) if mean_val is not None else None,
        std=round(float(std_val), 4) if std_val is not None else None,
        min_val=float(min_val) if min_val is not None else None,
        max_val=float(max_val) if max_val is not None else None,
        top_values=top_values,
    )


def check_quality(
    source: str | Path | pd.DataFrame,
    config: CheckConfig | None = None,
    primary_keys: list[str] | None = None,
    sql: str | None = None,
    encoding: str | None = None,
    delimiter: str | None = None,
) -> QualityReport:
    """
    执行完整的数据质量检查。

    Args:
        source: 文件路径（CSV/Parquet/JSON）、pandas DataFrame、或占位（当 sql 非空时）
        config: 检查配置（来自 YAML），为 None 时使用默认配置
        primary_keys: 主键列名列表
        sql: DuckDB SQL 查询（替代文件路径）
        encoding: CSV 文件编码（默认 UTF-8）
        delimiter: CSV 分隔符（默认自动检测）
    """
    if config is None:
        config = CheckConfig.default()

    con = duckdb.connect()
    source_expr, source_label = _register_source(
        con, source, sql=sql, encoding=encoding, delimiter=delimiter
    )

    # 基本信息
    total_rows = con.sql(f"SELECT COUNT(*) FROM {source_expr}").fetchone()[0]
    schema = _get_schema(con, source_expr)

    report = QualityReport(
        source=source_label,
        total_rows=total_rows,
        total_columns=len(schema),
    )

    actual_columns = {name for name, _ in schema}

    # ── 0. 空数据检查 ──
    if total_rows == 0:
        report.issues.append(Issue(
            message="文件为空（0 行数据）",
            severity=Severity.ERROR,
            check_type="empty_data",
        ))
        return report

    # ── 1. Schema 验证 ──
    if config.expected_columns is not None:
        expected = set(config.expected_columns)
        missing = expected - actual_columns
        extra = actual_columns - expected
        if missing:
            report.issues.append(Issue(
                message=f"缺失预期列: {sorted(missing)}",
                severity=Severity.ERROR,
                check_type="schema_missing_columns",
            ))
        if extra:
            report.issues.append(Issue(
                message=f"发现意外列: {sorted(extra)}",
                severity=Severity.WARNING,
                check_type="schema_extra_columns",
            ))

    # ── 2. 逐列检查 ──
    for col_name, col_type in schema:
        col_report = _get_column_stats(con, source_expr, col_name, col_type, total_rows)
        report.columns.append(col_report)

        threshold = config.get_null_threshold(col_name)
        rule = config.column_rules.get(col_name)

        # 空值率超阈值
        if col_report.null_pct > threshold:
            report.issues.append(Issue(
                message=f"列 '{col_name}' 空值率 {col_report.null_pct}% 超过阈值 {threshold}%",
                severity=Severity.WARNING,
                column=col_name,
                check_type="null_threshold",
            ))

        # 常量列
        if col_report.unique_count == 1 and total_rows > 1:
            report.issues.append(Issue(
                message=f"列 '{col_name}' 只有一个唯一值，可能是常量列",
                severity=Severity.WARNING,
                column=col_name,
                check_type="constant_column",
            ))

        # 疑似 ID 列
        if (col_report.unique_count == total_rows
                and total_rows > 100
                and not _is_numeric_type(col_type)):
            report.issues.append(Issue(
                message=f"列 '{col_name}' 每行都唯一，可能是 ID 列",
                severity=Severity.INFO,
                column=col_name,
                check_type="possible_id",
            ))

        # ── 列级规则检查 ──
        if rule:
            # not_null
            if rule.not_null and col_report.null_count > 0:
                report.issues.append(Issue(
                    message=f"列 '{col_name}' 要求非空，但存在 {col_report.null_count} 个空值",
                    severity=Severity.ERROR,
                    column=col_name,
                    check_type="not_null",
                ))

            # unique
            if rule.unique:
                dup = con.sql(f"""
                    SELECT COALESCE(SUM(__c - 1), 0) FROM (
                        SELECT COUNT(*) AS __c
                        FROM {source_expr}
                        WHERE "{col_name}" IS NOT NULL
                        GROUP BY "{col_name}"
                        HAVING __c > 1
                    )
                """).fetchone()[0]
                if dup > 0:
                    report.issues.append(Issue(
                        message=f"列 '{col_name}' 要求唯一，但存在 {int(dup)} 条重复值",
                        severity=Severity.ERROR,
                        column=col_name,
                        check_type="unique",
                    ))

            # 值域范围
            if rule.min_value is not None or rule.max_value is not None:
                conditions = []
                if rule.min_value is not None:
                    conditions.append(f'"{col_name}" < {rule.min_value}')
                if rule.max_value is not None:
                    conditions.append(f'"{col_name}" > {rule.max_value}')
                where = " OR ".join(conditions)
                violation_count = con.sql(f"""
                    SELECT COUNT(*) FROM {source_expr}
                    WHERE "{col_name}" IS NOT NULL AND ({where})
                """).fetchone()[0]
                if violation_count > 0:
                    lo = rule.min_value if rule.min_value is not None else "-∞"
                    hi = rule.max_value if rule.max_value is not None else "+∞"
                    report.issues.append(Issue(
                        message=f"列 '{col_name}' 有 {int(violation_count)} 行超出值域 [{lo}, {hi}]",
                        severity=Severity.ERROR,
                        column=col_name,
                        check_type="value_range",
                    ))

            # 允许值列表
            if rule.allowed_values is not None:
                values_str = ", ".join(f"'{v}'" for v in rule.allowed_values)
                bad_rows = con.sql(f"""
                    SELECT DISTINCT CAST("{col_name}" AS VARCHAR) AS val
                    FROM {source_expr}
                    WHERE "{col_name}" IS NOT NULL
                      AND CAST("{col_name}" AS VARCHAR) NOT IN ({values_str})
                """).fetchall()
                if bad_rows:
                    bad_vals = [r[0] for r in bad_rows]
                    report.issues.append(Issue(
                        message=f"列 '{col_name}' 包含非法值: {bad_vals}",
                        severity=Severity.ERROR,
                        column=col_name,
                        check_type="allowed_values",
                    ))

            # 类型检查
            if rule.expected_dtype is not None:
                if rule.expected_dtype.upper() not in col_type.upper():
                    report.issues.append(Issue(
                        message=f"列 '{col_name}' 预期类型 {rule.expected_dtype}，实际类型 {col_type}",
                        severity=Severity.ERROR,
                        column=col_name,
                        check_type="dtype_mismatch",
                    ))

    # ── 3. 完全重复行 ──
    dup_count = con.sql(f"""
        SELECT (SELECT COUNT(*) FROM {source_expr})
             - (SELECT COUNT(*) FROM (SELECT DISTINCT * FROM {source_expr}))
    """).fetchone()[0]
    report.duplicate_rows = int(dup_count)
    report.duplicate_pct = round(dup_count / total_rows * 100, 2) if total_rows > 0 else 0.0

    if report.duplicate_pct > config.duplicate_threshold:
        report.issues.append(Issue(
            message=f"发现 {report.duplicate_rows} 行完全重复（{report.duplicate_pct}%），超过阈值 {config.duplicate_threshold}%",
            severity=Severity.WARNING,
            check_type="duplicate_rows",
        ))

    # ── 4. 主键唯一性 ──
    if primary_keys:
        missing_pk = [c for c in primary_keys if c not in actual_columns]
        if missing_pk:
            report.issues.append(Issue(
                message=f"主键列不存在: {missing_pk}",
                severity=Severity.ERROR,
                check_type="pk_missing",
            ))
        else:
            pk_cols = ", ".join(f'"{c}"' for c in primary_keys)
            pk_dup = con.sql(f"""
                SELECT COALESCE(SUM(__c - 1), 0) FROM (
                    SELECT COUNT(*) AS __c FROM {source_expr}
                    GROUP BY {pk_cols} HAVING __c > 1
                )
            """).fetchone()[0]
            pk_key = ",".join(primary_keys)
            report.pk_duplicates[pk_key] = int(pk_dup)
            if pk_dup > 0:
                report.issues.append(Issue(
                    message=f"主键 {primary_keys} 存在 {int(pk_dup)} 条重复记录",
                    severity=Severity.ERROR,
                    check_type="pk_duplicate",
                ))

    # ── 5. 跨列检查 ──
    for cross_check in config.cross_column_checks:
        try:
            violation_count = con.sql(f"""
                SELECT COUNT(*) FROM {source_expr}
                WHERE NOT ({cross_check.expr})
            """).fetchone()[0]
            if violation_count > 0:
                report.issues.append(Issue(
                    message=f"跨列检查失败「{cross_check.description}」: {int(violation_count)} 行违反",
                    severity=Severity.ERROR,
                    check_type="cross_column",
                ))
        except duckdb.Error as e:
            report.issues.append(Issue(
                message=f"跨列检查表达式错误「{cross_check.expr}」: {e}",
                severity=Severity.ERROR,
                check_type="cross_column_error",
            ))

    con.close()
    return report
