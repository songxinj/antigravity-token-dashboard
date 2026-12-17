# Antigravity Token Dashboard

[简体中文](README.md) | English

[![CI](https://github.com/songxinj/antigravity-token-dashboard/actions/workflows/ci.yml/badge.svg)](https://github.com/songxinj/antigravity-token-dashboard/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)
![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)
![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero%20External-2EA043.svg)

An offline-first local analytics dashboard for **Antigravity** (IDE & CLI) conversation history. It aggregates and visualizes token consumption trends, reference cost estimates, output throughput speed, model distribution, tool call analytics, activity heatmaps, workspace leaderboards, context occupancy & compaction metrics, and per-conversation drill-downs (with automatic subagent rollups).

- **Zero External Dependencies**: Backend runs strictly on the Python 3.9+ standard library (`sqlite3`, `http.server`, etc.); frontend uses vanilla HTML/CSS/SVG + modular JavaScript with no build step or npm packages.
- **Read-Only & Privacy-First**: Reads local Antigravity data strictly in read-only mode, binds the local HTTP server exclusively to `127.0.0.1`, and never uploads personal conversations or usage telemetry.
- **Dual Mode (Local SQLite Server + Offline `file://`)**: Served locally with on-demand SQLite3 aggregation and true SQL pagination, while remaining 100% usable offline by opening `index.html` directly.

## Requirements

- **Runtime**: Python `3.9+` (standard library only) + any modern browser (Chrome / Edge / Firefox / Safari)
- **Frontend Tests (Optional)**: Node.js `18+` (uses built-in `node:test` and `node:assert` only)

## Quick Start

### Option 1: One-Click Refresh / Launch (Recommended)

- **Windows**: Double-click `refresh.bat` (pure ASCII + CRLF; auto-detects `python` or `py -3`)
- **macOS / Linux**: Run `bash refresh.sh` (pure ASCII + LF; auto-detects `python3` or `python`)

The launcher verifies `http://127.0.0.1:8765/api/health` (`ok === true` and `app === "antigravity-token-dashboard"`):
- If the local server is already running, it triggers `POST /api/sync` (with automatic retry on `409`) and opens the dashboard.
- Otherwise, it runs `collect.py`, starts `server.py`, and opens your browser.

> Override the port with the `PORT` environment variable, e.g., `PORT=8766 bash refresh.sh` or `set PORT=8766 && refresh.bat`.

### Option 2: Manual CLI / Server / Offline Mode

1. **Incremental sync (with unchanged fast-path) or full rebuild**:
   ```bash
   python collect.py
   python collect.py --full
   python collect.py --root "/path/to/.gemini/antigravity" --out "./data"
   ```
2. **Start the local HTTP server (default port `8765`)**:
   ```bash
   python server.py --port 8765
   python server.py --port 8765 --no-browser
   ```
3. **Pure offline mode**: After running `collect.py`, open `index.html` directly via `file://` (auto-loads `data/data.js`), or import `data/data.json` from the header.

## Read-Only Safety & Privacy

- **Strict Read-Only Source Access**:
  - Reads `conversation_summaries.db` and native `conversations/*.db` via SQLite read-only URI mode (`?mode=ro`, with lock-contention backoff and `?mode=ro&immutable=1` fallback when applicable). Never modifies source tables or history.
  - **SQLite WAL note**: When a source database is in WAL mode, SQLite's own read-lock coordination may touch the companion `-shm` shared-memory index file; the collector itself writes zero application files into the source directory.
  - Reads `transcript.jsonl` and Swarm `members.json` strictly read-only.
- **Network Boundary**:
  - The server listens on `127.0.0.1` only. All analytics run locally; **no conversation history, paths, or token records ever leave your machine**.
  - Outbound HTTP requests occur only for optional live FX / public reference pricing sync (`server_pricing.py`), fetching public exchange rates and OpenRouter's public model list with zero local data or credentials attached. Built-in reference rates are used automatically when offline.
- **Sharing Reminder**: `data/` and `*.sqlite` are excluded via `.gitignore`. Never include your local `data/` directory when sharing or committing.

## Key Features

- **Accurate Native DB Extraction**: Single-pass `os.scandir()` across `antigravity`, `antigravity-ide`, and `antigravity-cli`, decoding `gen_metadata` Protobuf billing structures (`input`, `cache_read`, `output`, `ctx_limit`), covering regular turns (`step_type=15`), context compactions (`step_type=23`), browser subagents (`step_type=85`), and rewind-safe `transcript.jsonl` fallback.
- **True Subagent Rollup & Human Quote Isolation**: Rolls up true subagents (`agent` non-empty or `user_msgs == 0`) under their root conversation while keeping human `@[Quote]` conversations isolated in their own workspace.
- **Reference Cost & Custom Pricing**: Built-in reference rates grouped by model family, USD/CNY switching, cache savings breakdown, local overrides persisted to `localStorage`, and optional live rate sync.
- **Rich Interactive Visualizations**:
  - Dual-line compact + exact numeric formatting across KPIs and tooltips;
  - Period-over-period (PoP) delta badges with intraday elapsed-time alignment;
  - Presets (`Today`, rolling `24h`, `Yesterday`, `3d`, `7d`, `30d`, `90d`, `All`, custom range), multi-select model/workspace filters, stacked vs. cumulative trends, activity heatmaps, and throughput speed distributions;
  - Multi-tab breakdown (**Conversations | Models | Tool Calls**), lazy-loaded detail drawer with context occupancy & compaction tracking, and formula-injection-safe UTF-8 BOM CSV export.
- **Local Server Engineering**: `gzip` compression, strong `ETag`/`304`, bounded API LRU cache, Windows `SO_EXCLUSIVEADDRUSE` port exclusivity, local `Host`/`Origin`/`Sec-Fetch-Site` enforcement, and atomic hot-reload of `collector/*.py`.

## Running Tests

All tests run with zero external dependencies (verified automatically on Ubuntu and Windows via GitHub Actions):

```bash
# Python syntax check & unit tests (77 tests)
python -m py_compile collect.py server.py server_api.py server_cache.py server_pricing.py server_reload.py server_support.py collector/*.py tests/*.py
python -m unittest discover -s tests -v

# Frontend syntax check & unit/UI tests (33 tests, requires Node.js 18+)
node --check assets/*.js assets/app/*.js
node --test tests/test_frontend.mjs tests/test_frontend_ui.mjs
```

## Project Structure

```text
antigravity-token-dashboard/
├── .github/workflows/ci.yml        # Cross-platform GitHub Actions CI (Ubuntu + Windows)
├── .gitattributes                  # Line-ending rules (.bat=CRLF, .sh & source=LF)
├── .gitignore                      # Ignores local personal data/, SQLite & cache files
├── LICENSE                         # MIT License
├── README.md                       # Chinese documentation
├── README_EN.md                    # English documentation
├── refresh.bat                     # Windows one-click sync/launch script
├── refresh.sh                      # macOS / Linux one-click sync/launch script
├── collect.py                      # Collector CLI entrypoint & compatibility facade
├── collector/                      # Modular read-only collector & SQLite query engine
├── server.py                       # Local HTTP/1.1 server entrypoint
├── server_api.py                   # SQLite query dispatch & /api/sync response packaging
├── server_cache.py                 # Static file cache, DB version cache & bounded API LRU
├── server_pricing.py               # Optional public FX & LLM API reference pricing sync
├── server_reload.py                # RW-locked atomic hot-reload for collector/*.py
├── server_support.py               # HTTP negotiation, ETag & static asset whitelist
├── index.html                      # Main dashboard page (online & offline file://)
├── assets/
│   ├── style.css & styles/         # Modular light/dark theme stylesheets
│   ├── charts.js & charts-*.js     # Zero-dependency SVG charting engine
│   └── app.js & app/               # Modular frontend state, filters, renderers & sync
├── tests/
│   ├── test_collect.py             # Collector, Protobuf, step 23/85 & cache unit tests
│   ├── test_db_api.py              # SQLite builder, queries, tools, pagination & CSV tests
│   ├── test_server.py              # Server security, retry, gzip/ETag & hot-reload tests
│   ├── test_frontend.mjs           # Frontend logic & API client Node unit tests
│   └── test_frontend_ui.mjs        # Frontend UI, drawer view-model, chart & CSS tests
└── data/                           # (Git-ignored) Local personal usage data & caches
```

## License

Licensed under the [MIT License](LICENSE).
