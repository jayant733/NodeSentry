# Watchtower

A system health monitor with configurable, **safe-by-default** auto-remediation and SQLite incident history.

Watchtower monitors CPU, memory, disk, and process count on a schedule. When a threshold is breached, it logs the incident, stores it in SQLite, sends an alert (console or Slack), and — if explicitly enabled — executes a remediation action.

## Installation

Requires Python 3.10+.

```bash
git clone https://github.com/jayant733/watchtower.git
cd watchtower
pip install -r requirements-dev.txt
pip install -e .
```

## Usage

```bash
watchtower check
watchtower init-config -o config.yaml
watchtower -c config.yaml run
watchtower history -n 10
```

## Dry-run safety

`dry_run: true` is enabled by default so remediations only log and notify what they would do until `dry_run: false` and the remediation's `enabled: true` flag are both set.

## Testing

```bash
pytest --cov=watchtower --cov-report=term-missing
ruff check watchtower/ tests/
```

## License

MIT — see [LICENSE](LICENSE).
