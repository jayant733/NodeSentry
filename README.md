# Watchtower

A system health monitor with configurable, **safe-by-default** auto-remediation, a CLI, a read-only web dashboard, and a Prometheus metrics agent.

Watchtower monitors CPU, memory, disk, and process count on a schedule. When a threshold is breached, it logs the incident, persists it in SQLite, sends an alert (console or Slack), and — if explicitly enabled — executes a remediation action.

[![CI](https://github.com/jayant733/watchtower/actions/workflows/ci.yml/badge.svg)](https://github.com/jayant733/watchtower/actions)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

---

## Table of contents

- [Design goals](#design-goals)
- [Dry-run by default](#dry-run-by-default)
- [Architecture](#architecture)
- [Installation](#installation)
- [Usage](#usage)
- [Configuration reference](#configuration-reference)
- [Fleet architecture](#fleet-architecture)
- [Web dashboard](#web-dashboard)
- [Deploying to Render](#deploying-to-render)
- [Testing](#testing)
- [Docker](#docker)
- [CI/CD](#cicd)
- [Project structure](#project-structure)
- [Known limitations](#known-limitations)
- [Next steps](#next-steps)
- [License](#license)

---

## Design goals

- Config-driven thresholds, notifiers, and remediations via validated YAML
- Pluggable checks, remediations, and alert channels via small abstract base classes
- Safe-by-default remediation model so destructive actions require explicit opt-in
- Persistent check and remediation history in SQLite
- Automated tests covering safety boundaries, config validation, storage, and HTTP endpoints
- Multiple run modes: CLI (`run` / `check` / `history`), read-only web dashboard (`serve`), and Prometheus agent (`agent`)

## Dry-run by default

Watchtower can be configured to terminate runaway processes and clean up old temporary files. Because misconfigured thresholds can cause unwanted side effects, `dry_run: true` is enabled by default.

In dry-run mode, every remediation still evaluates its full selection logic — computing exactly which files would be deleted or which process would be terminated — and logs and notifies the result without modifying the system. Real actions only run once `dry_run: false` and the individual remediation's `enabled: true` flag are both explicitly set in configuration.

## Architecture

```
watchtower/
├── checks.py          # Check (ABC) -> CPUCheck, MemoryCheck, DiskCheck, ProcessCountCheck
├── remediation.py     # Remediation (ABC) -> ClearTempFiles, KillRunawayProcess
├── notifiers.py       # Notifier (ABC) -> ConsoleNotifier, SlackNotifier
├── storage.py         # SQLite persistence, thread-safe (per-call connections)
├── config.py          # YAML loading, merge-with-defaults, validation
├── engine.py          # Orchestrates: run checks -> store -> remediate -> notify
├── logging_setup.py   # Rotating file + console logging
├── web.py             # Flask read-only dashboard, sparkline charts, and JSON API
├── metrics.py         # Prometheus Gauge registry (via prometheus_client)
├── agent.py           # Background check loop + /metrics HTTP endpoint
└── cli.py             # argparse CLI: run / check / history / init-config / serve / agent
```

Checks, remediations, and notifiers each implement a minimal abstract base class (`run()`, `apply()`, `send()`), so adding a new metric or alert channel only requires adding a subclass without modifying the core engine.

**Data flow for one check cycle:**

```
Engine.run_once()
  -> for each Check: check.run() -> CheckResult
  -> Storage.record_check(result)
  -> if result.breached:
       -> for each Notifier: notifier.send(result.message)
       -> for each Remediation where applies_to(result):
            -> remediation.apply(result) -> RemediationResult
            -> Storage.record_remediation(...)
            -> if dry_run: notify what WOULD have happened
```

## Installation

Requires Python 3.10+.

```bash
git clone https://github.com/jayant733/watchtower.git
cd watchtower
pip install -r requirements-dev.txt   # runtime + test + lint deps
pip install -e .                      # installs the `watchtower` CLI
```

Runtime-only install:

```bash
pip install -r requirements.txt
pip install -e .
```

## Usage

```bash
# Run all checks once, print results, exit 0 if clean / 1 if anything breached
watchtower check

# Generate a starter config file
watchtower init-config -o config.yaml

# Run continuously against a config (Ctrl+C to stop)
watchtower -c config.yaml run

# View recent breaches from SQLite
watchtower history -n 10

# Start the read-only web dashboard on port 8000
watchtower -c config.yaml serve --port 8000

# Start the Prometheus metrics agent on port 9100
watchtower -c config.yaml agent --port 9100
```

Example output of `watchtower check`:

```
cpu: 4.2% (threshold 90.0%) [ok]
memory: 61.3% (threshold 90.0%) [ok]
disk: 46.4% (threshold 90.0%) [ok]
process_count: 187.0 procs (threshold 500.0 procs) [ok]
```

Example output when a threshold is breached:

```
[ALERT] disk: 93.1% (threshold 90.0%) [BREACH]
[DRY-RUN] clear_temp_files: would delete 42 file(s) older than 24h under /tmp
```

## Configuration reference

See [`config/config.example.yaml`](config/config.example.yaml) for a full commented template.

| Field | Type | Purpose |
|---|---|---|
| `interval_seconds` | int | How often `run` and `agent` execute the check cycle |
| `dry_run` | bool | Safety switch — `true` logs/alerts only, no destructive action |
| `thresholds.cpu_percent` | float (0-100) | CPU breach threshold |
| `thresholds.memory_percent` | float (0-100) | Memory breach threshold |
| `thresholds.disk_percent` | float (0-100) | Disk breach threshold |
| `thresholds.max_processes` | int | Process-count breach threshold |
| `remediations.clear_temp_files.enabled` | bool | Enable temp-file cleanup remediation |
| `remediations.clear_temp_files.path` | str | Directory to clean |
| `remediations.clear_temp_files.max_age_hours` | float | Only delete files older than this |
| `remediations.kill_runaway_process.enabled` | bool | Enable process-kill remediation |
| `remediations.kill_runaway_process.cpu_threshold_percent` | float | Per-process CPU % trigger |
| `notifiers.console.enabled` | bool | Print alerts to stdout |
| `notifiers.slack.enabled` | bool | Send alerts to a Slack webhook |
| `notifiers.slack.webhook_url` | str | Required when Slack notifier is enabled |
| `storage.db_path` | str | SQLite database path |
| `logging.level` | str | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `logging.log_path` | str | Rotating log file path (5MB per file, 3 backups) |

Configuration is validated on load — out-of-range thresholds, malformed YAML, or an enabled Slack notifier without a webhook URL fail immediately with an explicit error.

## Fleet architecture

In addition to single-host CLI mode, Watchtower includes a lightweight Prometheus agent mode:

```
Prometheus (scrapes) --> Agent 1 (/metrics, port 9100)
                     --> Agent 2 (/metrics, port 9100)
                     --> Agent N (/metrics, port 9100)
```

**Implemented:**
- `watchtower agent` runs the standard checks on a background thread and serves Prometheus gauges (`watchtower_cpu_percent`, `watchtower_memory_percent`, `watchtower_disk_percent`, `watchtower_process_count`, `watchtower_check_breached`, `watchtower_last_check_timestamp_seconds`) at `/metrics` using `prometheus_client`.
- `deploy/prometheus.yml` and `deploy/docker-compose.yml` spin up a local demo stack with one agent, Prometheus, and Grafana.

**Try the demo stack:**

```bash
docker compose -f deploy/docker-compose.yml up
```

Then open:
- `http://localhost:9100/metrics` — raw Prometheus exposition output
- `http://localhost:9090` — Prometheus (try querying `watchtower_cpu_percent`)
- `http://localhost:3000` — Grafana (`admin` / `admin`); add `http://prometheus:9090` as a Prometheus data source

## Web dashboard

`watchtower serve` starts a read-only Flask dashboard:

- `/` — mobile-friendly HTML dashboard with live Chart.js sparklines and recent incidents
- `/api/status` — JSON endpoint returning current check values and `dry_run` state
- `/api/history` — JSON endpoint returning historical check values (`?name=cpu&limit=60`)
- `/healthz` — health check endpoint for load balancers and uptime probes

The dashboard is intentionally read-only and exposes no remediation triggers over HTTP.

## Deploying to Render

[`render.yaml`](render.yaml) configures the web dashboard for Render:

1. Push the repository to GitHub.
2. In Render, create a new Blueprint pointing to the repository.
3. Render builds from `requirements.txt` and starts `gunicorn -w 2 -b 0.0.0.0:$PORT wsgi:app`.

Manual settings (without Blueprint):
- Build command: `pip install -r requirements.txt`
- Start command: `gunicorn -w 2 -b 0.0.0.0:$PORT wsgi:app`

Note: Render's free web services sleep after inactivity and take a few seconds to cold-start on the next request.

## Testing

```bash
pytest --cov=watchtower --cov-report=term-missing
ruff check watchtower/ tests/
```

42 unit and integration tests covering:

- Breach/no-breach behavior for all check types (with mocked `psutil`)
- Config validation: missing file, malformed YAML, invalid thresholds, Slack enabled without webhook
- Remediation dry-run safety: asserting dry-run deletes zero files and terminates zero processes
- SQLite storage read/write, incident ordering, and chart history queries
- Notifier error handling (failed Slack requests log without crashing the loop)
- Web dashboard routes, `/api/status`, `/api/history`, and `/healthz`
- Prometheus `MetricsRegistry` isolation and `Agent` background loop / endpoints

`Storage` opens short-lived SQLite connections per call rather than keeping one connection open for the object's lifetime, avoiding `sqlite3.ProgrammingError` across threads when the Flask dashboard and background checks share the same database file.

## Docker

```bash
docker build -t watchtower .
docker run -v $(pwd)/config.yaml:/app/config.yaml watchtower -c config.yaml run
```

The container runs as a non-root `watchtower` user by default.

## CI/CD

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every push and PR to `main`:

- Lints with `ruff` and runs `pytest` with coverage on Python 3.10, 3.11, and 3.12
- Builds the Docker image to verify the `Dockerfile` stays working

## Project structure

```
watchtower/
├── .github/workflows/ci.yml
├── config/config.example.yaml
├── deploy/
│   ├── docker-compose.yml
│   └── prometheus.yml
├── tests/
│   ├── __init__.py
│   ├── test_agent.py
│   ├── test_checks.py
│   ├── test_config.py
│   ├── test_metrics.py
│   ├── test_notifiers.py
│   ├── test_remediation.py
│   ├── test_storage.py
│   └── test_web.py
├── watchtower/
│   ├── __init__.py
│   ├── agent.py
│   ├── checks.py
│   ├── cli.py
│   ├── config.py
│   ├── engine.py
│   ├── logging_setup.py
│   ├── metrics.py
│   ├── notifiers.py
│   ├── remediation.py
│   ├── storage.py
│   └── web.py
├── Dockerfile
├── LICENSE
├── Procfile
├── pyproject.toml
├── render.yaml
├── requirements.txt
├── requirements-dev.txt
├── wsgi.py
└── README.md
```

## Known limitations

- **`KillRunawayProcess` accuracy.** Per-process `psutil.cpu_percent()` can misreport on a zero-interval scan; not a replacement for OS-level cgroup limits in production.
- **SQLite persistence.** Works well for single-host history and the standalone dashboard; fleet-wide aggregation relies on Prometheus scraping `watchtower agent`.
- **Alert channels.** Only console and Slack notifiers are built in; additional channels (email, PagerDuty, Discord) require adding a `Notifier` subclass.
- **No alert deduplication in CLI mode.** Repeated breaches on consecutive cycles re-fire alerts until routed through Alertmanager.

## Next steps

- Alertmanager configuration for alert deduplication and routing across fleet agents
- Additional notifiers (SMTP email, PagerDuty, Discord)
- Service discovery in `prometheus.yml` (file_sd / DNS) instead of static targets
- Authentication on the web dashboard for long-lived public deployments
- Kubernetes DaemonSet manifests for multi-node deployments

## License

MIT — see [LICENSE](LICENSE).
