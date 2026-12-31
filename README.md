# BIOENERGY MONITOR — Smart Biogas & Power Monitoring System

A full-stack IoT and telemetry web application for monitoring organic waste feedstock, anaerobic digester sensor metrics, biogas yield, CHP electricity generation, safety threshold alerts, and daily/monthly performance reports.

## Live Website (Public HTTPS — Anytime, Anywhere)

- **Live Link**: **https://bioenergy-monitor.vercel.app**

Hosted on **Vercel** (frontend CDN with a clean HTTPS URL) proxying `/api/*` seamlessly to the **Railway** Python/Waitress backend with automatic 5-second simulator telemetry and zero-config SQLite cloud database (MySQL automatically used locally).

## One-Click Cloud Deployment

[![Deploy with Vercel](https://vercel.com/button)](https://vercel.com/new/clone?repository-url=https://github.com/anupnaik3025/Biogas-generation-and-power-generation) [![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/anupnaik3025/Biogas-generation-and-power-generation)

The repo includes [`vercel.json`](vercel.json) (clean `*.vercel.app` frontend URL proxying `/api/*` to Railway), [`render.yaml`](render.yaml), and [`Dockerfile`](Dockerfile).

## Features

- **System Dashboard**: 6 real-time KPI cards (`Biogas Yield`, `Electricity Generated`, `Waste Processed`, `Methane Purity (CH₄)`, `Digester Temperature`, `Active Power Output`), live backend/simulator status indicator, and dual real-time charts (`Biogas & Power Generation Trend` and `Live Sensor Pulse (5s Interval)`).
- **Waste Management**: Log organic feedstock batches (`Food waste`, `Vegetable peels`, `Cow dung`, `Garden waste`, `Agricultural residue`), filter the ledger, delete entries, and inspect feedstock composition charts.
- **Sensor Monitoring**: Live ESP32 / simulated telemetry stream (`temperature_c`, `pressure_kpa`, `gas_flow_lpm`, `methane_pct`, `power_kw`), 20-packet live trend graph, recent sensor log, and a built-in test payload sender for `/api/sensor-data`.
- **Biogas Production & Electricity Generation**: Cumulative, latest, average, and peak KPIs, interactive 14-day output bar charts, and forms to record or update daily production totals.
- **Alerts & Safety Thresholds**: Automatic open alerts when telemetry crosses safe operating bands or sensors disconnect, status filtering (`All`, `Open`, `Resolved`), single/bulk alert resolution, and configurable min/max limits for `temperature_c`, `pressure_kpa`, `gas_flow_lpm`, and `methane_pct`.
- **Reports & Export**: Combined daily and monthly summaries of waste intake, biogas yield, conversion ratio, and electricity generation with one-click CSV export.

## Working Screenshots

### System Dashboard
![System Dashboard](docs/screenshots/dashboard.png)

### Waste Management
![Waste Management](docs/screenshots/waste-management.png)

### Sensor Monitoring
![Sensor Monitoring](docs/screenshots/sensor-monitoring.png)

### Biogas Production
![Biogas Production](docs/screenshots/biogas-production.png)

### Electricity Generation
![Electricity Generation](docs/screenshots/electricity-generation.png)

### Alerts & Safety Thresholds
![Alerts and Safety Thresholds](docs/screenshots/alerts.png)

### Reports & Export
![Reports and Export](docs/screenshots/reports.png)

## Tech Stack

- **Frontend**: React 18, Vite 6, Recharts
- **Backend**: Python 3.12, Flask, Flask-CORS, python-dotenv
- **Database**: MySQL 8 (`mysql-connector-python`)

## Project Structure

```text
biogas-monitor/
├── run.py                        # Unified launcher (auto-starts MySQL, builds UI, runs HTTPS + HTTP)
├── start-server.bat              # One-click Windows launcher
├── start-server-background.vbs   # Silent background launcher for Windows Startup
├── trust-https-cert.bat          # One-time helper to trust local HTTPS certificate on Windows
├── backend/
│   ├── .env.example
│   ├── app.py
│   └── requirements.txt
├── database/
│   └── schema.sql
├── docs/
│   └── screenshots/
└── frontend/
    ├── index.html
    ├── package.json
    ├── vite.config.js
    └── src/
        ├── App.jsx
        ├── Icons.jsx
        ├── main.jsx
        └── styles.css
```

## Getting Started (Permanent Secure HTTPS Server)

### 1. Database Setup
Ensure MySQL is running (or let `run.py` auto-start local MySQL on Windows), then configure `backend/.env` from `backend/.env.example` (optional if using defaults; `app.py` also auto-initializes missing tables on startup):

```bash
mysql -h 127.0.0.1 -P 3306 -u root < database/schema.sql
```

### 2. Install Dependencies & Run (Single Command)

```bash
python -m venv .venv
.venv\Scripts\activate      # On Linux/macOS: source .venv/bin/activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
python run.py
```

On Windows you can also double-click **`start-server.bat`** (or use **`start-server-background.vbs`** in Windows Startup to keep it running permanently in the background).

`python run.py` automatically starts local MySQL if needed, builds the React frontend (`frontend/dist`), generates a local SAN TLS certificate (`backend/certs/cert.pem`, excluded from git), initializes the database, starts the 5-second simulator (when `SIMULATE=true`), and serves the application securely via **Cheroot (HTTPS)** + **Waitress (HTTP → HTTPS redirect)**:

- **Secure HTTPS Link**: **`https://127.0.0.1:5443/`** (also `https://localhost:5443/`)
- **HTTP Redirect**: **`http://127.0.0.1:5050/`** automatically redirects browsers to HTTPS (`/api/*` stays accessible over HTTP for ESP32 devices)
- **Trusting the Local Certificate (Optional)**: Double-click **`trust-https-cert.bat`** once on Windows and approve the prompt to remove browser self-signed certificate warnings.

*(Optional frontend dev mode with hot reload: run `npm run dev` inside `frontend/` on `http://127.0.0.1:5173`, which proxies `/api` to `http://127.0.0.1:5050`.)*

## ESP32 Sensor API

Send live sensor readings from an ESP32 or HTTP client to `POST /api/sensor-data`:

```json
{
  "temperature_c": 37.2,
  "pressure_kpa": 4.5,
  "gas_flow_lpm": 3.8,
  "methane_pct": 63.0
}
```
