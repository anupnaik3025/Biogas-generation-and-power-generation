import csv
import io
import math
import os
import random
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

try:
    import mysql.connector
except ImportError:
    mysql = None

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, redirect, request, send_from_directory
from flask_cors import CORS

BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR.parent
SCHEMA_PATH = ROOT_DIR / "database" / "schema.sql"
DIST_DIR = ROOT_DIR / "frontend" / "dist"
load_dotenv(BASE_DIR / ".env")

app = Flask(__name__, static_folder=None)
app.json.sort_keys = False
CORS(app)  # allow cross-origin calls if running separate dev server
_alert_lock = threading.Lock()
_sqlite_lock = threading.Lock()


def get_db_backend():
    """Return 'sqlite' or 'mysql' based on DB_BACKEND and configured env vars."""
    configured = os.getenv("DB_BACKEND", "auto").strip().lower()
    if configured in ("sqlite", "mysql"):
        return configured
    if os.getenv("DB_HOST") and mysql is not None:
        return "mysql"
    return "sqlite"


def _sqlite_path():
    raw = os.getenv("SQLITE_PATH", "").strip()
    path = Path(raw) if raw else (BASE_DIR / "data" / "biogas.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _db_config(include_db=True):
    cfg = {
        "host": os.getenv("DB_HOST", "127.0.0.1"),
        "port": int(os.getenv("DB_PORT", "3306")),
        "user": os.getenv("DB_USER", "root"),
        "password": os.getenv("DB_PASSWORD", ""),
    }
    if include_db:
        cfg["database"] = os.getenv("DB_NAME", "biogas_db")
    return cfg


def _init_sqlite():
    """Create SQLite schema and seed demo data if empty (used for zero-config cloud deploys)."""
    with _sqlite_lock:
        conn = sqlite3.connect(_sqlite_path(), timeout=15)
        try:
            cur = conn.cursor()
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS waste (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  waste_type TEXT NOT NULL,
                  quantity_kg REAL NOT NULL CHECK (quantity_kg > 0),
                  collected_on TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sensor_readings (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  temperature_c REAL,
                  pressure_kpa REAL,
                  gas_flow_lpm REAL,
                  methane_pct REAL DEFAULT 62.0,
                  power_kw REAL DEFAULT 0.0,
                  source TEXT,
                  recorded_at TEXT DEFAULT (datetime('now', 'localtime'))
                );
                CREATE INDEX IF NOT EXISTS idx_recorded_at ON sensor_readings (recorded_at);
                CREATE TABLE IF NOT EXISTS biogas_production (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  volume_m3 REAL NOT NULL,
                  produced_on TEXT NOT NULL UNIQUE
                );
                CREATE TABLE IF NOT EXISTS electricity (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  energy_kwh REAL NOT NULL,
                  generated_on TEXT NOT NULL UNIQUE
                );
                CREATE TABLE IF NOT EXISTS alerts (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  alert_type TEXT NOT NULL,
                  message TEXT NOT NULL,
                  is_resolved INTEGER DEFAULT 0,
                  created_at TEXT DEFAULT (datetime('now', 'localtime'))
                );
                CREATE TABLE IF NOT EXISTS thresholds (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  parameter TEXT NOT NULL UNIQUE,
                  min_value REAL NOT NULL,
                  max_value REAL NOT NULL
                );
                """
            )
            cur.executemany(
                "INSERT OR IGNORE INTO thresholds (parameter, min_value, max_value) VALUES (?, ?, ?)",
                [
                    ("temperature_c", 25, 40),
                    ("pressure_kpa", 0, 8),
                    ("gas_flow_lpm", 1, 20),
                    ("methane_pct", 50, 75),
                ],
            )
            today = date.today()
            if cur.execute("SELECT COUNT(*) FROM waste").fetchone()[0] == 0:
                cur.executemany(
                    "INSERT INTO waste (waste_type, quantity_kg, collected_on) VALUES (?, ?, ?)",
                    [
                        ("Food waste", 12, today.isoformat()),
                        ("Vegetable peels", 8, (today - timedelta(days=1)).isoformat()),
                    ],
                )
            sample_gas = [
                (1.1, 6), (1.3, 5), (1.2, 4), (1.5, 3), (1.4, 2), (1.6, 1), (1.5, 0)
            ]
            for vol, days_ago in sample_gas:
                d_str = (today - timedelta(days=days_ago)).isoformat()
                cur.execute(
                    "INSERT OR IGNORE INTO biogas_production (volume_m3, produced_on) VALUES (?, ?)",
                    (vol, d_str),
                )
                cur.execute(
                    "INSERT OR IGNORE INTO electricity (energy_kwh, generated_on) VALUES (?, ?)",
                    (round(vol * 1.5, 2), d_str),
                )
            conn.commit()
        finally:
            conn.close()


def ensure_database():
    """Initialize database (SQLite or MySQL), apply schema upgrades, and seed defaults."""
    if get_db_backend() == "sqlite":
        _init_sqlite()
        return

    db_name = os.getenv("DB_NAME", "biogas_db")
    conn = mysql.connector.connect(**_db_config(include_db=False))
    try:
        cur = conn.cursor()
        try:
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{db_name}`")
            cur.execute(f"USE `{db_name}`")
            cur.execute("SHOW TABLES LIKE 'thresholds'")
            has_tables = bool(cur.fetchone())

            if not has_tables and SCHEMA_PATH.exists():
                sql_lines = [
                    line for line in SCHEMA_PATH.read_text(encoding="utf-8").splitlines()
                    if not line.strip().startswith("--")
                ]
                for stmt in "\n".join(sql_lines).split(";"):
                    stmt = stmt.strip()
                    if not stmt:
                        continue
                    upper = stmt.upper()
                    if upper.startswith("CREATE DATABASE") or upper.startswith("USE "):
                        continue
                    cur.execute(stmt)
                conn.commit()
            else:
                # Safe incremental schema upgrades for existing databases
                cur.execute(
                    """SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
                       WHERE TABLE_SCHEMA=%s AND TABLE_NAME='sensor_readings'""",
                    (db_name,),
                )
                cols = {row[0] for row in cur.fetchall()}
                if "methane_pct" not in cols:
                    cur.execute("ALTER TABLE sensor_readings ADD COLUMN methane_pct DECIMAL(5,2) DEFAULT 62.00")
                if "power_kw" not in cols:
                    cur.execute("ALTER TABLE sensor_readings ADD COLUMN power_kw DECIMAL(6,2) DEFAULT 0.00")
                cur.execute(
                    "UPDATE sensor_readings SET methane_pct=62.00 WHERE methane_pct IS NULL"
                )
                cur.execute(
                    "UPDATE sensor_readings SET power_kw=ROUND(COALESCE(gas_flow_lpm,0)*0.45, 2) WHERE power_kw IS NULL"
                )
                cur.execute(
                    """INSERT IGNORE INTO thresholds (parameter, min_value, max_value)
                       VALUES ('methane_pct', 50, 75)"""
                )
                conn.commit()
        finally:
            cur.close()
    finally:
        conn.close()


def _normalize_param(v):
    if isinstance(v, date) and not isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    return v


def query(sql, params=()):
    """Run one SQL statement against MySQL or SQLite and return rows as JSON-safe dicts."""
    if get_db_backend() == "sqlite":
        sqlite_sql = sql.replace("%s", "?")
        norm_params = tuple(_normalize_param(p) for p in params)
        with _sqlite_lock:
            db = sqlite3.connect(_sqlite_path(), timeout=15)
            db.row_factory = sqlite3.Row
            try:
                cur = db.cursor()
                cur.execute(sqlite_sql, norm_params)
                rows = cur.fetchall() if cur.description else []
                db.commit()
                return [dict(r) for r in rows]
            finally:
                db.close()

    db = mysql.connector.connect(**_db_config(include_db=True))
    try:
        cur = db.cursor(dictionary=True)
        try:
            cur.execute(sql, params)
            rows = cur.fetchall() if cur.with_rows else []
            db.commit()
            return [
                {
                    k: float(v) if isinstance(v, Decimal) else str(v) if isinstance(v, (date, datetime)) else v
                    for k, v in r.items()
                }
                for r in rows
            ]
        finally:
            cur.close()
    finally:
        db.close()


def _latest_sensor_row():
    rows = query("SELECT * FROM sensor_readings ORDER BY id DESC LIMIT 1")
    if not rows:
        return None
    row = rows[0]
    ts = row.get("recorded_at")
    try:
        recorded_dt = datetime.fromisoformat(str(ts))
        age = max(0, int((datetime.now() - recorded_dt).total_seconds()))
    except (TypeError, ValueError):
        age = 999999
    row["age"] = age
    return row


def add_alert(kind, message):
    """Create an open alert unless an identical alert type is already unresolved."""
    with _alert_lock:
        if not query("SELECT id FROM alerts WHERE alert_type=%s AND is_resolved=0", (kind,)):
            query("INSERT INTO alerts (alert_type, message) VALUES (%s,%s)", (kind, message))


def _compute_power_kw(flow_lpm, methane_pct):
    """Estimate active CHP power output (kW) from biogas flow and methane purity."""
    return round(max(0.0, flow_lpm * (methane_pct / 62.0) * 0.45), 2)


def save_reading(t, p, f, source, methane_pct=None, power_kw=None, recorded_at=None):
    ch4 = round(float(methane_pct), 2) if methane_pct is not None else 62.0
    kw = round(float(power_kw), 2) if power_kw is not None else _compute_power_kw(f, ch4)
    ts = recorded_at if recorded_at is not None else datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    query(
        """INSERT INTO sensor_readings
           (temperature_c,pressure_kpa,gas_flow_lpm,methane_pct,power_kw,source,recorded_at)
           VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (t, p, f, ch4, kw, source, ts),
    )

    limits = {r["parameter"]: r for r in query("SELECT * FROM thresholds")}

    temp = limits.get("temperature_c")
    if temp:
        if t > temp["max_value"]:
            add_alert("High temperature", f"Temperature is {t} °C (max {temp['max_value']} °C)")
        elif t < temp["min_value"]:
            add_alert("Low temperature", f"Temperature is {t} °C (min {temp['min_value']} °C)")

    pres = limits.get("pressure_kpa")
    if pres:
        if p > pres["max_value"]:
            add_alert("High pressure", f"Pressure is {p} kPa (max {pres['max_value']} kPa)")
        elif p < pres["min_value"]:
            add_alert("Low pressure", f"Pressure is {p} kPa (min {pres['min_value']} kPa)")

    flow = limits.get("gas_flow_lpm")
    if flow:
        if f < flow["min_value"]:
            add_alert("Low gas flow", f"Flow is {f} L/min (min {flow['min_value']} L/min)")
        elif f > flow["max_value"]:
            add_alert("High gas flow", f"Flow is {f} L/min (max {flow['max_value']} L/min)")

    ch4_lim = limits.get("methane_pct")
    if ch4_lim:
        if ch4 < ch4_lim["min_value"]:
            add_alert("Low methane purity", f"Methane purity is {ch4}% (min {ch4_lim['min_value']}%)")
        elif ch4 > ch4_lim["max_value"]:
            add_alert("High methane reading", f"Methane purity is {ch4}% (max {ch4_lim['max_value']}%)")


def _emit_simulated_reading(recorded_at=None):
    t = round(random.uniform(35.0, 40.6), 1)
    p = round(random.uniform(2.5, 8.3), 2)
    f = round(random.uniform(0.9, 6.2), 2)
    ch4 = round(random.uniform(58.5, 65.8), 1)
    kw = _compute_power_kw(f, ch4)
    save_reading(t, p, f, "simulated", methane_pct=ch4, power_kw=kw, recorded_at=recorded_at)


def _seed_initial_pulse():
    """Ensure the live 5s pulse chart has an initial series when simulated mode starts."""
    existing = query("SELECT COUNT(*) AS c FROM sensor_readings")[0]["c"]
    if existing < 8:
        now = datetime.now()
        needed = 8 - existing
        for i in range(needed, 0, -1):
            ts = (now - timedelta(seconds=i * 5)).strftime("%Y-%m-%d %H:%M:%S")
            _emit_simulated_reading(recorded_at=ts)
    _emit_simulated_reading()


def simulator():
    while True:  # fake a reading every 5 seconds
        time.sleep(5)
        try:
            _emit_simulated_reading()
        except Exception as error:
            print("Simulator:", error)


def _hourly_trend(today_biogas, today_elec, latest_reading):
    """Build daytime hourly biogas & power trend anchored to DB totals and live readings."""
    slots = ["06:00", "08:00", "10:00", "12:00", "14:00", "16:00", "18:00"]
    weights = [0.72, 0.88, 0.96, 1.08, 1.04, 1.12, 0.94]
    base_gas = max(0.2, today_biogas / 7.0)
    base_kw = max(0.5, (today_elec / 7.0) * 1.6)
    if latest_reading:
        live_kw = float(latest_reading.get("power_kw") or 0)
        if live_kw > 0:
            base_kw = max(base_kw, live_kw)
        live_flow_m3h = float(latest_reading.get("gas_flow_lpm") or 0) * 0.06
        if live_flow_m3h > 0:
            base_gas = max(base_gas, live_flow_m3h)
    return [
        {
            "hour": slot,
            "biogas_m3h": round(base_gas * w, 2),
            "power_kw": round(base_kw * w, 2),
        }
        for slot, w in zip(slots, weights)
    ]


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    host = (urlsplit(f"//{request.host}").hostname or "").lower()
    # Skip HSTS on loopback hosts so browsers don't force other local HTTP ports to HTTPS
    if request.is_secure and host not in ("localhost", "127.0.0.1", "::1"):
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.before_request
def redirect_http_browser_to_https():
    """Redirect browser HTTP page requests to HTTPS when local TLS is enabled, keeping /api/* open for ESP32."""
    if os.getenv("ENABLE_HTTPS", "false").strip().lower() not in ("true", "1", "yes"):
        return None
    if request.is_secure or request.path.startswith("/api/"):
        return None
    https_port = int(os.getenv("HTTPS_PORT", "5443"))
    parsed_host = urlsplit(f"//{request.host}").hostname or "127.0.0.1"
    host_netloc = f"[{parsed_host}]" if ":" in parsed_host else parsed_host
    target = f"https://{host_netloc}:{https_port}{request.full_path.rstrip('?')}"
    return redirect(target, code=302)


if mysql is not None:
    @app.errorhandler(mysql.connector.Error)
    def mysql_db_error(error):
        return jsonify(error=f"Database error: {error.msg}"), 500


@app.errorhandler(sqlite3.Error)
def sqlite_db_error(error):
    return jsonify(error=f"Database error: {error}"), 500


@app.get("/api/health")
def health():
    query("SELECT 1 AS ok")
    return jsonify(status="ok", database=get_db_backend())


@app.get("/api/dashboard")
def dashboard():
    total = lambda col, table: query(f"SELECT COALESCE(SUM({col}),0) AS v FROM {table}")[0]["v"]
    today_str = date.today().isoformat()
    today_waste = query("SELECT COALESCE(SUM(quantity_kg),0) AS v FROM waste WHERE collected_on=%s", (today_str,))[0]["v"]
    today_gas = query("SELECT COALESCE(SUM(volume_m3),0) AS v FROM biogas_production WHERE produced_on=%s", (today_str,))[0]["v"]
    today_elec = query("SELECT COALESCE(SUM(energy_kwh),0) AS v FROM electricity WHERE generated_on=%s", (today_str,))[0]["v"]
    waste_count = query("SELECT COUNT(*) AS v FROM waste")[0]["v"]
    open_alerts = query("SELECT COUNT(*) AS v FROM alerts WHERE is_resolved=0")[0]["v"]

    latest_reading = _latest_sensor_row()
    connected = bool(latest_reading) and latest_reading["age"] < 15

    pulse_rows = query(
        """SELECT id, temperature_c, pressure_kpa, gas_flow_lpm,
                  COALESCE(methane_pct, 62.0) AS methane_pct,
                  COALESCE(power_kw, 0.0) AS power_kw,
                  source, recorded_at
           FROM sensor_readings ORDER BY id DESC LIMIT 15"""
    )
    pulse = []
    for row in reversed(pulse_rows):
        ts = str(row["recorded_at"])
        time_label = ts.split(" ")[1] if " " in ts else ts
        pulse.append(
            {
                "time": time_label,
                "methane_pct": row["methane_pct"],
                "temperature_c": row["temperature_c"],
                "pressure_kpa": row["pressure_kpa"],
                "gas_flow_lpm": row["gas_flow_lpm"],
                "power_kw": row["power_kw"],
            }
        )

    thresholds_map = {r["parameter"]: r for r in query("SELECT * FROM thresholds")}

    return jsonify(
        waste_kg=total("quantity_kg", "waste"),
        biogas_m3=total("volume_m3", "biogas_production"),
        electricity_kwh=total("energy_kwh", "electricity"),
        today_waste_kg=today_waste,
        today_biogas_m3=today_gas,
        today_electricity_kwh=today_elec,
        waste_count=waste_count,
        open_alerts=open_alerts,
        status="Attention needed" if open_alerts else "Normal",
        connected=connected,
        simulate=os.getenv("SIMULATE", "").strip().lower() in ("true", "1", "yes"),
        latest_sensor=latest_reading,
        thresholds=thresholds_map,
        hourly_trend=_hourly_trend(today_gas, today_elec, latest_reading),
        sensor_pulse=pulse,
    )


@app.route("/api/waste", methods=["GET", "POST"])
def waste():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        try:  # validate input
            raw_kind = data.get("waste_type")
            if not isinstance(raw_kind, str):
                raise ValueError("Invalid waste type")
            kind = raw_kind.strip()
            qty = float(data["quantity_kg"])
            day = date.fromisoformat(str(data["collected_on"]))
            if not kind or len(kind) > 50 or not math.isfinite(qty) or not (0 < qty < 100000):
                raise ValueError("Invalid waste fields")
        except (KeyError, ValueError, TypeError):
            return jsonify(error="Enter a valid type (max 50 chars), positive quantity (<100000), and date"), 400
        query("INSERT INTO waste (waste_type,quantity_kg,collected_on) VALUES (%s,%s,%s)", (kind, qty, day))
        return jsonify(message="Saved"), 201
    return jsonify(query("SELECT id, waste_type, quantity_kg, collected_on FROM waste ORDER BY collected_on DESC, id DESC"))


@app.delete("/api/waste/<int:waste_id>")
def delete_waste(waste_id):
    if not query("SELECT id FROM waste WHERE id=%s", (waste_id,)):
        return jsonify(error="Waste record not found"), 404
    query("DELETE FROM waste WHERE id=%s", (waste_id,))
    return jsonify(message="Deleted")


@app.post("/api/sensor-data")  # ESP32 sends JSON here
def sensor_data():
    d = request.get_json(silent=True) or {}
    try:
        t = float(d["temperature_c"])
        p = float(d["pressure_kpa"])
        f = float(d["gas_flow_lpm"])
        ch4 = float(d["methane_pct"]) if d.get("methane_pct") is not None else None
        kw = float(d["power_kw"]) if d.get("power_kw") is not None else None
        if not all(math.isfinite(v) for v in (t, p, f)):
            raise ValueError("Non-finite value")
        if ch4 is not None and (not math.isfinite(ch4) or not (0 <= ch4 <= 100)):
            raise ValueError("Invalid methane percentage")
        if kw is not None and (not math.isfinite(kw) or not (0 <= kw <= 9999)):
            raise ValueError("Invalid power value")
        if not (-100 <= t <= 200 and 0 <= p <= 9999 and 0 <= f <= 9999):
            raise ValueError("Out of range")
    except (KeyError, ValueError, TypeError):
        return jsonify(error="Missing or invalid sensor values"), 400
    save_reading(t, p, f, d.get("source") if isinstance(d.get("source"), str) and d.get("source").strip() else "esp32", methane_pct=ch4, power_kw=kw)
    return jsonify(message="Saved"), 201


@app.get("/api/sensors/latest")
def latest():
    latest_reading = _latest_sensor_row()
    connected = bool(latest_reading) and latest_reading["age"] < 15  # stale data means offline
    if not connected:
        add_alert("Sensor disconnected", "No reading in the last 15 seconds")
    history = query(
        """SELECT id, temperature_c, pressure_kpa, gas_flow_lpm,
                  COALESCE(methane_pct, 62.0) AS methane_pct,
                  COALESCE(power_kw, 0.0) AS power_kw,
                  source, recorded_at
           FROM sensor_readings ORDER BY id DESC LIMIT 20"""
    )
    return jsonify(
        connected=connected,
        reading=latest_reading,
        history=history,
    )


@app.route("/api/biogas", methods=["GET", "POST"])
def biogas():
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        try:
            vol = float(d["volume_m3"])
            day = date.fromisoformat(str(d["produced_on"]))
            if not math.isfinite(vol) or not (0 <= vol < 100000):
                raise ValueError("Invalid volume")
        except (KeyError, ValueError, TypeError):
            return jsonify(error="Enter a valid non-negative biogas volume and date"), 400
        if get_db_backend() == "sqlite":
            query(
                """INSERT INTO biogas_production (volume_m3, produced_on) VALUES (%s, %s)
                   ON CONFLICT(produced_on) DO UPDATE SET volume_m3 = excluded.volume_m3""",
                (vol, day),
            )
        else:
            query(
                """INSERT INTO biogas_production (volume_m3, produced_on) VALUES (%s, %s)
                   ON DUPLICATE KEY UPDATE volume_m3 = VALUES(volume_m3)""",
                (vol, day),
            )
        return jsonify(message="Biogas record saved"), 201
    return jsonify(query("SELECT produced_on AS day, volume_m3 AS value FROM biogas_production ORDER BY produced_on"))


@app.route("/api/electricity", methods=["GET", "POST"])
def electricity():
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        try:
            kwh = float(d["energy_kwh"])
            day = date.fromisoformat(str(d["generated_on"]))
            if not math.isfinite(kwh) or not (0 <= kwh < 100000):
                raise ValueError("Invalid energy")
        except (KeyError, ValueError, TypeError):
            return jsonify(error="Enter a valid non-negative energy (kWh) and date"), 400
        if get_db_backend() == "sqlite":
            query(
                """INSERT INTO electricity (energy_kwh, generated_on) VALUES (%s, %s)
                   ON CONFLICT(generated_on) DO UPDATE SET energy_kwh = excluded.energy_kwh""",
                (kwh, day),
            )
        else:
            query(
                """INSERT INTO electricity (energy_kwh, generated_on) VALUES (%s, %s)
                   ON DUPLICATE KEY UPDATE energy_kwh = VALUES(energy_kwh)""",
                (kwh, day),
            )
        return jsonify(message="Electricity record saved"), 201
    return jsonify(query("SELECT generated_on AS day, energy_kwh AS value FROM electricity ORDER BY generated_on"))


@app.get("/api/alerts")
def alerts():
    return jsonify(query("SELECT id, alert_type, message, is_resolved, created_at FROM alerts ORDER BY id DESC LIMIT 50"))


@app.put("/api/alerts/<int:alert_id>")
def resolve(alert_id):
    if not query("SELECT id FROM alerts WHERE id=%s", (alert_id,)):
        return jsonify(error="Alert not found"), 404
    query("UPDATE alerts SET is_resolved=1 WHERE id=%s", (alert_id,))
    return jsonify(message="Resolved")


@app.put("/api/alerts/resolve-all")
def resolve_all():
    query("UPDATE alerts SET is_resolved=1 WHERE is_resolved=0")
    return jsonify(message="All open alerts resolved")


@app.route("/api/thresholds", methods=["GET", "PUT"])
def thresholds():
    if request.method == "PUT":
        d = request.get_json(silent=True) or {}
        try:
            low = float(d["min_value"])
            high = float(d["max_value"])
            name = d.get("parameter")
            if not isinstance(name, str) or not name.strip():
                raise ValueError("Invalid parameter")
            if not (math.isfinite(low) and math.isfinite(high)) or not (-999999 <= low < high <= 999999):
                raise ValueError("Invalid bounds")
        except (KeyError, ValueError, TypeError):
            return jsonify(error="Minimum must be a valid number below maximum"), 400
        if not query("SELECT id FROM thresholds WHERE parameter=%s", (name,)):
            return jsonify(error="Unknown threshold parameter"), 404
        query("UPDATE thresholds SET min_value=%s, max_value=%s WHERE parameter=%s", (low, high, name))
    return jsonify(query("SELECT id, parameter, min_value, max_value FROM thresholds ORDER BY id"))


def report_rows():
    fmt = "%Y-%m" if request.args.get("type") == "monthly" else "%Y-%m-%d"
    # combine waste, gas and power per period
    if get_db_backend() == "sqlite":
        return query(
            """SELECT strftime(%s, d) AS period, SUM(w) AS waste_kg, SUM(g) AS biogas_m3, SUM(e) AS energy_kwh
          FROM (SELECT collected_on d, quantity_kg w, 0 g, 0 e FROM waste
          UNION ALL SELECT produced_on, 0, volume_m3, 0 FROM biogas_production
          UNION ALL SELECT generated_on, 0, 0, energy_kwh FROM electricity) x
          WHERE d IS NOT NULL
          GROUP BY period ORDER BY period DESC""",
            (fmt,),
        )
    return query(
        """SELECT DATE_FORMAT(d,%s) AS period, SUM(w) AS waste_kg, SUM(g) AS biogas_m3, SUM(e) AS energy_kwh
      FROM (SELECT collected_on d, quantity_kg w, 0 g, 0 e FROM waste
      UNION ALL SELECT produced_on, 0, volume_m3, 0 FROM biogas_production
      UNION ALL SELECT generated_on, 0, 0, energy_kwh FROM electricity) x
      WHERE d IS NOT NULL
      GROUP BY period ORDER BY period DESC""",
        (fmt,),
    )


@app.get("/api/reports")
def reports():
    return jsonify(report_rows())


@app.get("/api/reports/download")
def download():
    report_type = "monthly" if request.args.get("type") == "monthly" else "daily"
    out = io.StringIO()
    writer = csv.DictWriter(out, ["period", "waste_kg", "biogas_m3", "energy_kwh"])
    writer.writeheader()
    writer.writerows(report_rows())
    return Response(
        out.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=biogas-report-{report_type}.csv"},
    )


@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def serve_frontend(path):
    """Serve the built React SPA and static assets from a single server."""
    if path == "api" or path.startswith("api/"):
        return jsonify(error="API endpoint not found"), 404

    dist_root = DIST_DIR.resolve()
    index_file = dist_root / "index.html"
    if not index_file.exists():
        return (
            jsonify(error="Frontend build not found. Run 'npm run build' in frontend/ or launch via run.py."),
            503,
        )

    if path:
        target = (dist_root / path).resolve()
        if target.is_file() and target.is_relative_to(dist_root):
            return send_from_directory(dist_root, path)

    return send_from_directory(dist_root, "index.html", max_age=0)


def ensure_tls_cert():
    """Generate a local SAN TLS certificate (localhost, 127.0.0.1, ::1) if missing."""
    import ipaddress
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    cert_dir = BASE_DIR / "certs"
    cert_file = cert_dir / "cert.pem"
    key_file = cert_dir / "key.pem"

    if not cert_file.exists() or not key_file.exists():
        cert_dir.mkdir(parents=True, exist_ok=True)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = issuer = x509.Name(
            [
                x509.NameAttribute(NameOID.COMMON_NAME, "BIOENERGY MONITOR Localhost"),
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "BIOENERGY MONITOR"),
            ]
        )
        now = datetime.now(timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=825))
            .add_extension(
                x509.SubjectAlternativeName(
                    [
                        x509.DNSName("localhost"),
                        x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
                        x509.IPAddress(ipaddress.IPv6Address("::1")),
                    ]
                ),
                critical=False,
            )
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=True,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=True,
                    crl_sign=True,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(
                x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
                critical=False,
            )
            .sign(key, hashes.SHA256())
        )
        key_file.write_bytes(
            key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.TraditionalOpenSSL,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )
        cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))

    return cert_file, key_file


def start_server():
    try:
        ensure_database()
        print(f"Database ready ({get_db_backend()}).")
    except Exception as error:
        print("Database init warning:", error)

    if os.getenv("SIMULATE", "").strip().lower() in ("true", "1", "yes"):
        try:
            _seed_initial_pulse()
        except Exception as error:
            print("Initial simulator reading:", error)
        threading.Thread(target=simulator, daemon=True).start()

    http_port = int(os.getenv("PORT", "5050"))
    https_port = int(os.getenv("HTTPS_PORT", "5443"))
    enable_https = os.getenv("ENABLE_HTTPS", "false").strip().lower() in ("true", "1", "yes")

    if enable_https:
        try:
            from cheroot.wsgi import Server as CherootServer
            from cheroot.ssl.builtin import BuiltinSSLAdapter
            from waitress import serve

            cert_file, key_file = ensure_tls_cert()
            https_server = CherootServer(("0.0.0.0", https_port), app, numthreads=8)
            https_server.ssl_adapter = BuiltinSSLAdapter(str(cert_file), str(key_file))
            https_errors = []

            def _run_https():
                try:
                    https_server.start()
                except Exception as exc:
                    https_errors.append(exc)
                    print("HTTPS server error:", exc)

            threading.Thread(target=_run_https, daemon=True).start()
            deadline = time.time() + 5.0
            while not https_server.ready and not https_errors and time.time() < deadline:
                time.sleep(0.05)

            if https_errors:
                raise https_errors[0]
            if not https_server.ready:
                raise TimeoutError(f"HTTPS server did not become ready on port {https_port}")

            print(f"BIOENERGY MONITOR (HTTPS) running at https://127.0.0.1:{https_port}/")
            print(f"BIOENERGY MONITOR (HTTP->HTTPS) running at http://127.0.0.1:{http_port}/")
            serve(app, host="0.0.0.0", port=http_port, threads=8)
            return
        except Exception as error:
            print("HTTPS init warning (falling back to HTTP):", error)

    print(f"BIOENERGY MONITOR running at http://0.0.0.0:{http_port}/")
    try:
        from waitress import serve

        serve(app, host="0.0.0.0", port=http_port, threads=8)
    except ImportError:
        app.run(host="0.0.0.0", port=http_port)  # fallback if waitress is not installed


if __name__ == "__main__":
    start_server()
