"""命令行入口"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from .checker import check_quality
from .config import CheckConfig
from .display import print_report
from .models import QualityReport, Severity

app = typer.Typer(help="dqc - 数据质量检查工具")
console = Console()

_BASELINE_DIR = Path(".dqc/baselines")


def _should_fail(report: QualityReport, fail_on: str) -> bool:
    """根据 fail_on 级别决定是否返回非零退出码"""
    if fail_on == "error":
        return report.has_errors
    elif fail_on == "warning":
        return report.has_warnings
    elif fail_on == "info":
        return report.has_issues
    return False


def _save_baseline(report: QualityReport, name: str) -> Path:
    """保存报告为基线 JSON"""
    _BASELINE_DIR.mkdir(parents=True, exist_ok=True)
    path = _BASELINE_DIR / f"{name}.json"
    path.write_text(report.to_json(), encoding="utf-8")
    return path


def _load_baseline(name: str) -> dict | None:
    """加载已保存的基线"""
    path = _BASELINE_DIR / f"{name}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _print_baseline_diff(current: QualityReport, baseline: dict) -> None:
    """输出当前报告与基线的对比"""
    table = Table(title="📈 与基线对比", show_lines=True)
    table.add_column("指标", style="cyan")
    table.add_column("基线", justify="right")
    table.add_column("当前", justify="right")
    table.add_column("变化", justify="right")

    b_rows = baseline.get("total_rows", 0)
    table.add_row(
        "行数",
        f"{b_rows:,}",
        f"{current.total_rows:,}",
        _diff_str(current.total_rows - b_rows),
    )

    b_dup = baseline.get("duplicate_rows", 0)
    table.add_row(
        "重复行",
        f"{b_dup:,}",
        f"{current.duplicate_rows:,}",
        _diff_str(current.duplicate_rows - b_dup, invert=True),
    )

    b_errors = baseline.get("summary", {}).get("errors", 0)
    b_warnings = baseline.get("summary", {}).get("warnings", 0)
    c_errors = len(current.issues_by_severity(Severity.ERROR))
    c_warnings = len(current.issues_by_severity(Severity.WARNING))

    table.add_row("错误数", str(b_errors), str(c_errors), _diff_str(c_errors - b_errors, invert=True))
    table.add_row("警告数", str(b_warnings), str(c_warnings), _diff_str(c_warnings - b_warnings, invert=True))

    console.print(table)


def _diff_str(diff: int | float, invert: bool = False) -> str:
    """格式化差异值，正数红色负数绿色（invert 反转语义）"""
    if diff == 0:
        return "[dim]0[/dim]"
    is_bad = diff > 0 if not invert else diff > 0
    style = "red" if is_bad else "green"
    return f"[{style}]{diff:+,}[/{style}]"


@app.command()
def check(
    path: Optional[Path] = typer.Argument(None, help="文件路径（CSV/Parquet/JSON）"),
    sql: Optional[str] = typer.Option(None, "--sql", help="DuckDB SQL 查询（替代文件路径）"),
    primary_key: Optional[list[str]] = typer.Option(None, "--pk", help="主键列名（可多次指定）"),
    config_path: Optional[Path] = typer.Option(None, "--config", "-c", help="YAML 规则配置文件"),
    null_threshold: Optional[float] = typer.Option(None, "--null-threshold", "-n", help="空值百分比告警阈值（覆盖配置）"),
    duplicate_threshold: Optional[float] = typer.Option(None, "--dup-threshold", "-d", help="重复行百分比告警阈值（覆盖配置）"),
    encoding: Optional[str] = typer.Option(None, "--encoding", "-e", help="CSV 文件编码（如 gbk, latin1）"),
    delimiter: Optional[str] = typer.Option(None, "--delimiter", help="CSV 分隔符（如 |, \\t）"),
    output: Optional[str] = typer.Option(None, "--output", "-o", help="输出格式: json"),
    fail_on: Optional[str] = typer.Option(None, "--fail-on", help="失败级别: error, warning, info"),
    save_baseline: Optional[str] = typer.Option(None, "--save-baseline", help="保存当前结果为基线（指定名称）"),
    baseline: Optional[str] = typer.Option(None, "--baseline", "-b", help="与已保存的基线对比"),
) -> None:
    """检查数据文件的质量"""
    if path is None and sql is None:
        console.print("[red]错误: 必须指定文件路径或 --sql 查询[/red]")
        raise typer.Exit(code=2)

    # 加载配置
    config = CheckConfig.from_yaml(config_path) if config_path else CheckConfig.default()

    # CLI 参数覆盖配置文件
    if null_threshold is not None:
        config.null_threshold = null_threshold
    if duplicate_threshold is not None:
        config.duplicate_threshold = duplicate_threshold
    if fail_on is not None:
        config.fail_on = fail_on

    source = path if path else ""
    report = check_quality(
        source=source,
        config=config,
        primary_keys=primary_key,
        sql=sql,
        encoding=encoding,
        delimiter=delimiter,
    )

    # 输出
    if output == "json":
        typer.echo(report.to_json())
    else:
        print_report(report, config=config)

    # 基线对比
    if baseline:
        baseline_data = _load_baseline(baseline)
        if baseline_data:
            _print_baseline_diff(report, baseline_data)
        else:
            console.print(f"[yellow]基线 '{baseline}' 不存在，跳过对比[/yellow]")

    # 保存基线
    if save_baseline:
        saved_path = _save_baseline(report, save_baseline)
        console.print(f"[dim]基线已保存: {saved_path}[/dim]")

    # 退出码
    should_fail = _should_fail(report, config.fail_on)
    raise typer.Exit(code=1 if should_fail else 0)


@app.command()
def compare(
    file_a: Path = typer.Argument(..., help="基准文件"),
    file_b: Path = typer.Argument(..., help="对比文件"),
    config_path: Optional[Path] = typer.Option(None, "--config", "-c", help="YAML 规则配置文件"),
) -> None:
    """对比两个文件的质量指标差异"""
    config = CheckConfig.from_yaml(config_path) if config_path else CheckConfig.default()
    report_a = check_quality(file_a, config=config)
    report_b = check_quality(file_b, config=config)

    table = Table(title=f"质量对比: {file_a.name} vs {file_b.name}", show_lines=True)
    table.add_column("指标", style="cyan")
    table.add_column(file_a.name, justify="right")
    table.add_column(file_b.name, justify="right")
    table.add_column("差异", justify="right")

    table.add_row(
        "行数",
        f"{report_a.total_rows:,}",
        f"{report_b.total_rows:,}",
        _diff_str(report_b.total_rows - report_a.total_rows),
    )
    table.add_row(
        "列数",
        str(report_a.total_columns),
        str(report_b.total_columns),
        _diff_str(report_b.total_columns - report_a.total_columns),
    )
    table.add_row(
        "重复行",
        f"{report_a.duplicate_rows:,}",
        f"{report_b.duplicate_rows:,}",
        _diff_str(report_b.duplicate_rows - report_a.duplicate_rows, invert=True),
    )

    e_a = len(report_a.issues_by_severity(Severity.ERROR))
    e_b = len(report_b.issues_by_severity(Severity.ERROR))
    w_a = len(report_a.issues_by_severity(Severity.WARNING))
    w_b = len(report_b.issues_by_severity(Severity.WARNING))
    table.add_row("错误数", str(e_a), str(e_b), _diff_str(e_b - e_a, invert=True))
    table.add_row("警告数", str(w_a), str(w_b), _diff_str(w_b - w_a, invert=True))

    # 逐列空值对比（共有列）
    cols_a = {c.name: c for c in report_a.columns}
    cols_b = {c.name: c for c in report_b.columns}
    shared_cols = set(cols_a) & set(cols_b)

    for col_name in sorted(shared_cols):
        ca, cb = cols_a[col_name], cols_b[col_name]
        diff = round(cb.null_pct - ca.null_pct, 2)
        table.add_row(
            f"  {col_name} 空值%",
            f"{ca.null_pct}%",
            f"{cb.null_pct}%",
            _diff_str(diff, invert=True),
        )

    console.print(table)


if __name__ == "__main__":
    app()
