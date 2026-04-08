"""Rich 终端输出格式化 — 支持严重级别区分"""

from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .config import CheckConfig
from .models import Issue, QualityReport, Severity

console = Console()

_SEVERITY_STYLES = {
    Severity.ERROR: ("bold red", "❌"),
    Severity.WARNING: ("yellow", "⚠"),
    Severity.INFO: ("dim", "ℹ"),
}


def print_report(
    report: QualityReport,
    config: CheckConfig | None = None,
) -> None:
    """将质量报告以美观的表格形式输出到终端"""
    null_threshold = config.null_threshold if config else 5.0

    # 文件概览
    console.print()
    console.print(
        Panel(
            f"[bold]{report.source}[/bold]\n"
            f"行数: {report.total_rows:,}  |  列数: {report.total_columns}  |  "
            f"重复行: {report.duplicate_rows:,} ({report.duplicate_pct}%)",
            title="📊 数据概览",
            border_style="blue",
        )
    )

    # 列详情表
    table = Table(title="列质量详情", show_lines=True)
    table.add_column("列名", style="cyan", no_wrap=True)
    table.add_column("类型", style="dim")
    table.add_column("空值", justify="right")
    table.add_column("空值%", justify="right")
    table.add_column("唯一值", justify="right")
    table.add_column("统计/Top值", max_width=40)

    for col in report.columns:
        # 使用配置的阈值来决定颜色，而非硬编码
        col_threshold = null_threshold
        if config:
            col_threshold = config.get_null_threshold(col.name)
        null_style = "red bold" if col.null_pct > col_threshold else "green"
        null_pct_str = f"[{null_style}]{col.null_pct}%[/{null_style}]"

        if col.mean is not None:
            stats = f"mean={col.mean}, std={col.std}, [{col.min_val} ~ {col.max_val}]"
        elif col.top_values:
            top3 = col.top_values[:3]
            stats = ", ".join(f"{k}({v})" for k, v in top3)
        else:
            stats = "-"

        table.add_row(
            col.name,
            col.dtype,
            f"{col.null_count:,}",
            null_pct_str,
            f"{col.unique_count:,}",
            stats,
        )

    console.print(table)

    # 按严重级别分组输出问题
    if report.issues:
        _print_issues(report)
    else:
        console.print(
            Panel("[green bold]✅ 未发现质量问题[/green bold]", border_style="green")
        )
    console.print()


def _print_issues(report: QualityReport) -> None:
    """按严重级别分组输出问题"""
    lines: list[str] = []

    for severity in (Severity.ERROR, Severity.WARNING, Severity.INFO):
        issues = report.issues_by_severity(severity)
        if not issues:
            continue
        style, icon = _SEVERITY_STYLES[severity]
        for issue in issues:
            lines.append(f"[{style}]{icon} [{severity.value.upper()}] {issue.message}[/{style}]")

    errors = len(report.issues_by_severity(Severity.ERROR))
    warnings = len(report.issues_by_severity(Severity.WARNING))
    infos = len(report.issues_by_severity(Severity.INFO))
    summary = f"  共 {errors} 错误, {warnings} 警告, {infos} 信息"
    lines.append(f"\n[dim]{summary}[/dim]")

    border = "red" if errors > 0 else "yellow" if warnings > 0 else "blue"
    console.print(Panel("\n".join(lines), title="检查结果", border_style=border))
