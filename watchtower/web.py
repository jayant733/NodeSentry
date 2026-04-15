"""Read-only web dashboard."""
from __future__ import annotations

from flask import Flask, jsonify, render_template_string

from watchtower.checks import build_default_checks
from watchtower.config import AppConfig
from watchtower.storage import Storage

PAGE_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Watchtower</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 720px; margin: 2rem auto; padding: 0 1rem;
           background: #0d0d0f; color: #e8e8ea; }
    .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0.7rem; margin-bottom: 1.5rem; }
    .card { background: #17171a; border-radius: 10px; padding: 0.9rem 1rem; }
    table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
    td, th { text-align: left; padding: 0.45rem 0.3rem; border-bottom: 1px solid #232326; }
  </style>
</head>
<body>
  <h1>Watchtower</h1>
  <div class="grid">
    {% for c in checks %}
    <div class="card">
      <div>{{ c.name }}</div>
      <div><strong>{{ "%.1f"|format(c.value) }}</strong> (threshold {{ "%.0f"|format(c.threshold) }})</div>
    </div>
    {% endfor %}
  </div>
  <h2>Recent incidents</h2>
  <table>
    <tr><th>Time (UTC)</th><th>Message</th></tr>
    {% for row in incidents %}
    <tr><td>{{ row['timestamp'] }}</td><td>{{ row['message'] }}</td></tr>
    {% else %}
    <tr><td colspan="2">No recorded incidents.</td></tr>
    {% endfor %}
  </table>
</body>
</html>
"""


def create_app(config: AppConfig) -> Flask:
    app = Flask(__name__)
    checks = build_default_checks(config.thresholds)
    storage = Storage(config.storage["db_path"])

    @app.route("/")
    def dashboard():
        results = [c.run() for c in checks]
        incidents = storage.recent_incidents(limit=15)
        return render_template_string(PAGE_TEMPLATE, checks=results, incidents=incidents)

    @app.route("/api/status")
    def api_status():
        results = [c.run() for c in checks]
        return jsonify({
            "dry_run": config.dry_run,
            "checks": [
                {
                    "name": r.name, "value": r.value, "threshold": r.threshold,
                    "breached": r.breached, "timestamp": r.timestamp,
                }
                for r in results
            ],
        })

    @app.route("/healthz")
    def healthz():
        return jsonify({"status": "ok"})

    return app
