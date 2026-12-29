<div align="center">

# Antigravity Token Dashboard

**Zero-dependency, offline-first local analytics dashboard for Antigravity (IDE & CLI)**

Ever wondered how many tokens you've burned in Antigravity, how much prompt caching saved you, or which workspace & subagent consumes the most quota?<br>
Launch in 30 seconds and analyze usage and estimated costs on your machine.

[简体中文](README.md) | English

[![CI](https://github.com/songxinj/antigravity-token-dashboard/actions/workflows/ci.yml/badge.svg)](https://github.com/songxinj/antigravity-token-dashboard/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)
![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)
![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero%20External-2EA043.svg)
![Local First](https://img.shields.io/badge/Privacy-100%25%20Local%20%26%20Read--Only-7C3AED.svg)

[Highlights](#highlights) · [Screenshots](#screenshots) · [Quick Start](#quick-start) · [Privacy & Safety](#privacy--safety) · [Architecture & API](docs/ARCHITECTURE.md)

<br>

![Antigravity Token Dashboard Overview](docs/screenshots/dashboard-overview.png)

<sub>* Rendered from local <b>synthetic demo data</b> — zero real conversations or workspace paths included. Note: UI labels are currently in Simplified Chinese.</sub>

</div>

---

## Highlights

- **Zero External Dependencies**: Powered strictly by the Python 3.9+ standard library (`sqlite3`, `http.server`) and vanilla HTML/CSS/SVG + modular JS — no `pip install`, no `npm install`, no build step.
- **Local, Read-Only Analytics**: The server listens on `127.0.0.1` and opens native Antigravity databases in read-only mode. Usage analysis works offline without the `agy` CLI.
- **Accurate Native Billing & Subagent Rollups**: Decodes native `.db` `gen_metadata` Protobuf records across regular turns, context compactions, and browser subagents; automatically rolls up true subagents under their parent conversation while keeping human `@[Quote]` chats isolated.
- **Fast Local SQLite Queries & Incremental Sync**: Powered by an in-place incremental SQLite3 index with millisecond on-demand aggregation, true SQL pagination, auto-sync, inline sync metadata, and cross-tab sync coordination.

---

## Screenshots

| Workspace Leaderboard · Activity Heatmap · Speed & TTFT | Detail Drawer · Subagent & Compaction Tracking |
| :---: | :---: |
| ![Workspace leaderboard, activity heatmap, output speed, and TTFT](docs/screenshots/dashboard-analytics.png) | ![Light theme conversation detail drawer](docs/screenshots/dashboard-drawer.png) |

<details>
<summary>Expand full-page screenshot (Light Theme)</summary>
<br>

![Antigravity Token Dashboard light theme full preview](docs/screenshots/dashboard-light.png)

</details>

### Dark Theme Preview

| Dark Theme · Overview & Cost Analytics | Dark Theme · Detail Drawer · Subagent & Compaction |
| :---: | :---: |
| ![Dark theme overview and cost analytics](docs/screenshots/dashboard-dark-overview.png) | ![Dark theme conversation detail drawer](docs/screenshots/dashboard-dark-drawer.png) |

---

## Key Features

- **Account Quota**: The header shows remaining five-hour and weekly quotas by model group. Click the quota bar for precise percentages and reset countdowns, and press `Esc` to close it. Date, model, and workspace filters apply only to usage data.
- **Usage & Costs**: Compact and exact token totals appear side by side and wrap on narrow screens. Blue means input, purple means cache reads, and pink means output across usage, trends, and costs. Compare periods, switch between USD and CNY, estimate cache savings, customize model prices, or sync public prices.
- **Speed & Latency**: Output speed measures tokens per second, and time to first token (TTFT) measures the wait for the first text output. Overview cards, tables, and the detail drawer show median latency, P90, and valid sample counts. Hover over a heading for its definition or a chart for interval values, and click the output speed heading (输出速度) for detailed analysis.
- **Multi-Dimensional Visual Analytics**: Daily/hourly/cumulative trends, model breakdown donut, tool call analytics (count / tokens / duration / success rate), workspace leaderboard, weekday × hour activity heatmap, and output speed & TTFT trends/distributions.
- **Conversation Drill-Down Drawer**: Inspect live context occupancy vs. `ctx_limit`, compaction counts & token overhead, main vs. subagent token split, subagent drill-downs, and per-request token/speed/TTFT charts.
- **Built for Daily Speed**: Seamless light/dark themes, flexible presets (`Today`, `24h`, `Yesterday`, `3d`, `7d`, `30d`, `90d`, `All`, custom range), grouped model-family & multi-select workspace filters, URL-persisted view state, keyboard shortcuts (`/` search, `r` sync, `[` / `]` preset cycling), and **Conversations / Models / Tool Calls** tabs with one-click conversation ID copy.

---

## Quick Start

### Requirements

- **Runtime**: Python `3.9+` (standard library only) + any modern browser
- **Frontend Tests (Optional)**: Node.js `18+` (built-in `node:test` only)

### Launch in 30 Seconds (Recommended)

```bash
git clone https://github.com/songxinj/antigravity-token-dashboard.git
cd antigravity-token-dashboard

# Windows (or double-click refresh.bat)
refresh.bat

# macOS / Linux
bash refresh.sh
```

The launcher automatically detects whether the local server is already running:
- **Not running**: Incrementally scans `~/.gemini/antigravity` (covering both `antigravity-ide` and `antigravity-cli`), starts `http://127.0.0.1:8765`, and opens your browser.
- **Already running**: Triggers an incremental sync via `POST /api/sync` and opens the refreshed dashboard.

> Override the default port via `PORT`, e.g., `PORT=8766 bash refresh.sh` or `set PORT=8766 && refresh.bat`.

<details>
<summary>Manual CLI / Custom Data Path</summary>

1. **Incremental sync or full rebuild**:
   ```bash
   python collect.py
   python collect.py --full                # Full cold rebuild ignoring cache
   python collect.py --root "/path/to/.gemini/antigravity" --out "./data"
   ```
2. **Start the local HTTP server**:
   ```bash
   python server.py --port 8765
   python server.py --port 8765 --no-browser
   ```

</details>

---

## Privacy & Safety

- **Strict Read-Only Access**: Native SQLite databases are opened with read-only URI mode (`?mode=ro`), and `transcript.jsonl` / Swarm metadata are read-only parsed. Source history is never modified.
- **Loopback-Only & Hardened HTTP**: Server binds strictly to `127.0.0.1` with `Host` / `Origin` / `Sec-Fetch-Site` enforcement, `CSP`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and static path allowlisting.
- **Quota & Pricing Requests**: When the dashboard opens, the server can run `agy usage --json` locally, and the CLI may contact the provider using your signed-in account. Usage analytics still work if the CLI is missing. Manual or enabled automatic price sync fetches public exchange rates and model prices.
- **Safe Sharing**: `data/` and `*.sqlite` are excluded via `.gitignore`. Never commit or share your local `data/` directory.

---

## Architecture, API & Tests

For Protobuf decoding rules, billing & subagent rollup semantics, local HTTP API endpoints, security boundaries, and full directory layout, see [**Architecture & API Documentation (docs/ARCHITECTURE.md)**](docs/ARCHITECTURE.md).

All tests run with zero external dependencies (verified on Ubuntu, Windows & macOS across Python 3.9 / 3.11 via GitHub Actions):

```bash
# Python syntax check & unit tests
python -B -c "import py_compile, pathlib; [py_compile.compile(str(f), doraise=True) for f in sorted(pathlib.Path('.').rglob('*.py')) if '__pycache__' not in f.parts]"
python -B -m unittest discover -s tests -v

# Frontend syntax check & unit/UI tests (requires Node.js 18+)
python -B -c "import subprocess, pathlib; [subprocess.run(['node', '--check', str(f)], check=True) for f in sorted(pathlib.Path('assets').rglob('*.js'))]"
node --test tests/test_frontend.mjs tests/test_frontend_ui.mjs
```

---

## License

Licensed under the [MIT License](LICENSE). If this dashboard helps you track your Antigravity usage, consider giving it a **Star** or opening an Issue / PR!
