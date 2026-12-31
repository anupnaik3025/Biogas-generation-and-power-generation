import csv
import io
import math
import os
import random
import threading
import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv
from flask import Flask, Response, jsonify, request, send_from_directory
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


def ensure_database():
    """Initialize database, apply schema upgrades, and seed default thresholds/readings."""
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


def query(sql, params=()):
    """Run one SQL statement and return rows as JSON-safe dicts."""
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

    if recorded_at is not None:
        query(
            """INSERT INTO sensor_readings
               (temperature_c,pressure_kpa,gas_flow_lpm,methane_pct,power_kw,source,recorded_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s)""",
            (t, p, f, ch4, kw, source, recorded_at),
        )
    else:
        query(
            """INSERT INTO sensor_readings
               (temperature_c,pressure_kpa,gas_flow_lpm,methane_pct,power_kw,source)
               VALUES (%s,%s,%s,%s,%s,%s)""",
            (t, p, f, ch4, kw, source),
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


@app.errorhandler(mysql.connector.Error)
def db_error(error):
    return jsonify(error=f"Database error: {error.msg}"), 500


@app.get("/api/health")
def health():
    query("SELECT 1 AS ok")
    return jsonify(status="ok")


@app.get("/api/dashboard")
def dashboard():
    total = lambda col, table: query(f"SELECT COALESCE(SUM({col}),0) AS v FROM {table}")[0]["v"]
    today_str = date.today().isoformat()
    today_waste = query("SELECT COALESCE(SUM(quantity_kg),0) AS v FROM waste WHERE collected_on=%s", (today_str,))[0]["v"]
    today_gas = query("SELECT COALESCE(SUM(volume_m3),0) AS v FROM biogas_production WHERE produced_on=%s", (today_str,))[0]["v"]
    today_elec = query("SELECT COALESCE(SUM(energy_kwh),0) AS v FROM electricity WHERE generated_on=%s", (today_str,))[0]["v"]
    waste_count = query("SELECT COUNT(*) AS v FROM waste")[0]["v"]
    open_alerts = query("SELECT COUNT(*) AS v FROM alerts WHERE is_resolved=0")[0]["v"]

    latest_rows = query(
        "SELECT *, TIMESTAMPDIFF(SECOND,recorded_at,NOW()) AS age FROM sensor_readings ORDER BY id DESC LIMIT 1"
    )
    latest_reading = latest_rows[0] if latest_rows else None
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
        ts = row["recorded_at"]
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
    rows = query(
        "SELECT *, TIMESTAMPDIFF(SECOND,recorded_at,NOW()) AS age FROM sensor_readings ORDER BY id DESC LIMIT 1"
    )
    connected = bool(rows) and rows[0]["age"] < 15  # stale data means offline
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
        reading=rows[0] if rows else None,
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


def start_server():
    try:
        ensure_database()
    except Exception as error:
        print("Database init warning:", error)

    if os.getenv("SIMULATE", "").strip().lower() in ("true", "1", "yes"):
        try:
            _seed_initial_pulse()
        except Exception as error:
            print("Initial simulator reading:", error)
        threading.Thread(target=simulator, daemon=True).start()

    port = int(os.getenv("PORT", "5050"))
    print(f"BIOENERGY MONITOR running at http://127.0.0.1:{port}")
    try:
        from waitress import serve

        serve(app, host="0.0.0.0", port=port, threads=8)
    except ImportError:
        app.run(host="0.0.0.0", port=port)  # fallback if waitress is not installed


if __name__ == "__main__":
    start_server()
