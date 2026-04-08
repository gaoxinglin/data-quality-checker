# dqc — Data Quality Checker

A lightweight, production-oriented CLI tool for validating data quality in CSV, Parquet, and JSON files. Powered by [DuckDB](https://duckdb.org/) for memory-efficient processing of large datasets.

## Features

- **DuckDB engine** — scans files via SQL without loading everything into memory; handles files larger than available RAM
- **Null detection** — per-column null counts and percentages with configurable thresholds
- **Duplicate detection** — full-row duplicates and primary key uniqueness checks
- **Schema validation** — detect missing or unexpected columns, type mismatches
- **Value constraints** — min/max ranges, allowed value lists, not-null and unique rules
- **Cross-column checks** — arbitrary SQL expressions (e.g. `end_date >= start_date`)
- **Severity levels** — issues classified as ERROR / WARNING / INFO with summary counts
- **YAML rule configs** — declare per-table quality rules in a config file
- **JSON output** — machine-readable reports for pipeline integration
- **Baseline comparison** — save a report snapshot and compare future runs against it
- **File comparison** — diff quality metrics between two files side by side
- **Multiple inputs** — file paths, pandas DataFrames, or raw DuckDB SQL queries
- **Encoding support** — handle non-UTF-8 CSV files (GBK, Latin-1, etc.) and custom delimiters

## Installation

### With uv (recommended)

```bash
# Clone and install
git clone https://github.com/<your-username>/data-quality-checker.git
cd data-quality-checker
uv sync

# Run
uv run dqc check data.csv
```

### With pip

```bash
pip install -e .
dqc check data.csv
```

## Quick Start

```bash
# Basic check on a CSV file
dqc check data.csv

# Check a Parquet file with primary key validation
dqc check orders.parquet --pk order_id

# Apply a YAML rule config
dqc check orders.csv --pk order_id --config rules.yaml

# Output as JSON (for pipeline integration)
dqc check data.csv --output json

# Compare two files
dqc compare before.csv after.csv

# Use a DuckDB SQL query as input
dqc check --sql "SELECT * FROM read_parquet('s3://bucket/data/*.parquet')"
```

## YAML Rule Config

Define quality expectations per table in a YAML file:

```yaml
thresholds:
  null_pct: 5.0          # warn if any column exceeds 5% nulls
  duplicate_pct: 1.0     # warn if duplicate rows exceed 1%

fail_on: error           # exit code 1 on: error | warning | info

expected_columns:        # schema contract
  - order_id
  - customer_id
  - product
  - quantity
  - price
  - status

columns:
  order_id:
    not_null: true
    unique: true
  customer_id:
    not_null: true
  price:
    not_null: true
    min_value: 0
    max_value: 100000
  quantity:
    not_null: true
    min_value: 1
  status:
    allowed_values:
      - completed
      - pending
      - shipped
      - cancelled

cross_column_checks:
  - expr: "quantity > 0 OR status = 'cancelled'"
    description: "quantity must be positive unless order is cancelled"
  - expr: "price >= 0"
    description: "price must not be negative"
```

Then run:

```bash
dqc check orders.csv --config rules.yaml --pk order_id
```

## CLI Reference

### `dqc check`

| Option | Description |
|--------|-------------|
| `PATH` | File to check (CSV / Parquet / JSON) |
| `--sql TEXT` | DuckDB SQL query (alternative to file path) |
| `--pk TEXT` | Primary key column(s), repeatable |
| `--config, -c PATH` | YAML rule config file |
| `--null-threshold, -n FLOAT` | Null percentage warning threshold (overrides config) |
| `--dup-threshold, -d FLOAT` | Duplicate row percentage threshold (overrides config) |
| `--encoding, -e TEXT` | CSV encoding (e.g. `gbk`, `latin1`) |
| `--delimiter TEXT` | CSV delimiter (e.g. `\|`, `\t`) |
| `--output, -o TEXT` | Output format: `json` for machine-readable output |
| `--fail-on TEXT` | Exit code 1 on: `error`, `warning`, or `info` |
| `--save-baseline TEXT` | Save current report as a named baseline |
| `--baseline, -b TEXT` | Compare against a previously saved baseline |

### `dqc compare`

```bash
dqc compare file_a.csv file_b.csv [--config rules.yaml]
```

Outputs a side-by-side diff of row counts, duplicate counts, error/warning counts, and per-column null percentages.

## Python API

Use `dqc` as a library in your own scripts or Airflow tasks:

```python
import pandas as pd
from dqc.checker import check_quality
from dqc.config import CheckConfig

# Check a file
report = check_quality("data.parquet")

# Check a DataFrame
df = pd.read_sql("SELECT * FROM orders", connection)
report = check_quality(df, primary_keys=["order_id"])

# Use a YAML config
config = CheckConfig.from_yaml("rules.yaml")
report = check_quality("data.csv", config=config)

# Access results programmatically
print(report.total_rows)
print(report.has_errors)
print(report.to_json())

for issue in report.issues:
    print(f"[{issue.severity.value}] {issue.message}")
```

## Project Structure

```
data-quality-checker/
├── pyproject.toml              # Project config and dependencies
├── uv.lock                     # Locked dependencies (via uv)
├── dqc/
│   ├── __init__.py
│   ├── models.py               # Severity, Issue, ColumnReport, QualityReport
│   ├── config.py               # YAML rule config loading
│   ├── checker.py              # DuckDB-powered check engine
│   ├── display.py              # Rich terminal output (severity-aware)
│   └── cli.py                  # Typer CLI (check + compare commands)
├── tests/
│   ├── test_checker.py         # 29 tests — engine, rules, encoding, perf
│   ├── test_cli.py             # 8 tests — exit codes, JSON, baselines
│   └── test_config.py          # 5 tests — YAML parsing, defaults
└── sample_data/
    ├── orders.csv              # Sample dataset with quality issues
    └── dqc_rules.yaml          # Example rule config
```

## Development

```bash
# Setup
uv sync

# Run tests
uv run pytest

# Run tests with verbose output
uv run pytest -v

# Run a single test
uv run pytest tests/test_checker.py::test_null_detection
```

## License

MIT
