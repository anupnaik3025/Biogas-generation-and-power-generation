import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Icon } from "./Icons.jsx";

const API = import.meta.env.VITE_API_URL || "/api";
const todayISO = () => {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
};
const formatTime = (d) =>
  d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" });

function useData(path, refreshKey = 0) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [lastUpdated, setLastUpdated] = useState(new Date());

  const load = useCallback(
    async (signal) => {
      try {
        const res = await fetch(API + path, { signal });
        if (!res.ok) {
          let msg = `Server error (${res.status})`;
          try {
            const body = await res.json();
            if (body?.error) msg = body.error;
          } catch {
            // ignore non-JSON body
          }
          setError(msg);
          return;
        }
        const json = await res.json();
        setData(json);
        setError("");
        setLastUpdated(new Date());
      } catch (err) {
        if (err?.name === "AbortError") return;
        setError("Cannot reach backend API. Verify Flask app.py and MySQL are running.");
      }
    },
    [path]
  );

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    const t = setInterval(() => load(controller.signal), 5000);
    return () => {
      controller.abort();
      clearInterval(t);
    };
  }, [load, refreshKey]);

  const reload = useCallback(() => load(), [load]);
  return { data, error, load: reload, lastUpdated };
}

async function send(path, method, body) {
  try {
    const res = await fetch(API + path, {
      method,
      headers: body !== undefined ? { "Content-Type": "application/json" } : {},
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    let data = {};
    try {
      data = await res.json();
    } catch {
      // ignore empty body
    }
    return { ok: res.ok, data };
  } catch {
    return { ok: false, data: { error: "Cannot reach backend API. Check that app.py is running." } };
  }
}

function SourcePill({ source, simulate }) {
  const isSim = source === "simulated" || (source == null && simulate);
  return (
    <span className={`source-pill ${isSim ? "sim" : "live"}`}>
      <Icon name={isSim ? "flask" : "pulse"} size={12} />
      {isSim ? "SIMULATED DATA" : "LIVE ESP32"}
    </span>
  );
}

function KpiCard({ title, value, subtitle, icon, source, simulate, tone = "emerald" }) {
  return (
    <div className="kpi-card">
      <div className="kpi-top">
        <span className="kpi-title">{title}</span>
        <span className={`kpi-icon ${tone}`}>
          <Icon name={icon} size={17} />
        </span>
      </div>
      <div className="kpi-value">{value}</div>
      <div className="kpi-bottom">
        <span className="kpi-sub">{subtitle}</span>
        {source !== false && <SourcePill source={source} simulate={simulate} />}
      </div>
    </div>
  );
}

function formatCell(col, val) {
  if (val === null || val === undefined) return "-";
  if (col === "is_resolved") {
    return (
      <span className={`status-badge ${val ? "resolved" : "open"}`}>
        {val ? "Resolved" : "Open"}
      </span>
    );
  }
  if (col === "source") {
    return (
      <span className={`source-pill ${val === "simulated" ? "sim" : "live"}`}>
        {String(val).toUpperCase()}
      </span>
    );
  }
  return String(val);
}

function Table({ rows, action }) {
  const cols = rows.length ? Object.keys(rows[0]) : [];
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            {cols.map((k) => (
              <th key={k}>{k.replaceAll("_", " ")}</th>
            ))}
            {action && rows.length > 0 && <th>Action</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.id ?? r.day ?? r.period ?? i}>
              {cols.map((k) => (
                <td key={k}>{formatCell(k, r[k])}</td>
              ))}
              {action && <td>{action(r)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <p className="empty-state">No records found yet.</p>}
    </div>
  );
}

function Load({ path, refreshKey, children }) {
  const { data, error, load } = useData(path, refreshKey);
  if (error) {
    return (
      <div className="banner banner-error">
        <span>
          <Icon name="alert" size={16} /> {error}
        </span>
        <button className="btn-outline-danger" onClick={load}>
          Retry API
        </button>
      </div>
    );
  }
  return data ? children(data, load) : <p className="loading-state">Loading live telemetry...</p>;
}

function Dashboard({ dashData }) {
  const d = dashData;
  const r = d.latest_sensor || {};
  const tempLim = d.thresholds?.temperature_c || { min_value: 25, max_value: 40 };
  const source = r.source || (d.simulate ? "simulated" : "esp32");

  return (
    <>
      <div className="section-header">
        <div>
          <h2>System Dashboard</h2>
          <p className="section-sub">Real-time overview of waste conversion, biogas yield, and power output.</p>
        </div>
        <SourcePill source={source} simulate={d.simulate} />
      </div>

      <div className="kpi-grid">
        <KpiCard
          title="Biogas Yield"
          value={`${Number(d.biogas_m3 ?? 0).toFixed(1)} m³`}
          subtitle={`Today: ${Number(d.today_biogas_m3 ?? 0).toFixed(2)} m³ · AD-01`}
          icon="flame"
          source={source}
          simulate={d.simulate}
        />
        <KpiCard
          title="Electricity Generated"
          value={`${Number(d.electricity_kwh ?? 0).toFixed(1)} kWh`}
          subtitle={`Active Load: ${Number(r.power_kw ?? 0).toFixed(2)} kW`}
          icon="bolt"
          source={source}
          simulate={d.simulate}
        />
        <KpiCard
          title="Waste Processed"
          value={`${Number(d.waste_kg ?? 0).toFixed(0)} kg`}
          subtitle={`Today: ${Number(d.today_waste_kg ?? 0).toFixed(0)} kg · ${d.waste_count ?? 0} batches`}
          icon="waste"
          source={source}
          simulate={d.simulate}
        />
        <KpiCard
          title="Methane Purity (CH₄)"
          value={`${Number(r.methane_pct ?? 62.0).toFixed(1)}%`}
          subtitle="Refreshes every 5s"
          icon="gauge"
          source={source}
          simulate={d.simulate}
        />
        <KpiCard
          title="Digester Temperature"
          value={`${Number(r.temperature_c ?? 0).toFixed(1)} °C`}
          subtitle={`Safe band (${tempLim.min_value}–${tempLim.max_value} °C)`}
          icon="thermometer"
          source={source}
          simulate={d.simulate}
        />
        <KpiCard
          title="Active Power Output"
          value={`${Number(r.power_kw ?? 0).toFixed(2)} kW`}
          subtitle={`CHP Generator #1 ${d.connected ? "online" : "standby"}`}
          icon="pulse"
          source={source}
          simulate={d.simulate}
        />
      </div>

      <div className="charts-grid">
        <div className="panel">
          <div className="panel-head">
            <div>
              <h3>Biogas &amp; Power Generation Trend</h3>
              <p className="panel-sub">Hourly biogas flow (m³/h) vs electricity output (kW)</p>
            </div>
            <SourcePill source={source} simulate={d.simulate} />
          </div>
          <div className="chart-box">
            <ResponsiveContainer width="100%" height={260}>
              <AreaChart data={d.hourly_trend || []} margin={{ top: 10, right: 12, left: -12, bottom: 0 }}>
                <defs>
                  <linearGradient id="gasGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#10b981" stopOpacity={0.28} />
                    <stop offset="95%" stopColor="#10b981" stopOpacity={0.02} />
                  </linearGradient>
                  <linearGradient id="pwrGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.25} />
                    <stop offset="95%" stopColor="#3b82f6" stopOpacity={0.02} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="hour" tick={{ fontSize: 11, fill: "#64748b" }} />
                <YAxis yAxisId="gas" tick={{ fontSize: 11, fill: "#059669" }} width={46} />
                <YAxis yAxisId="pwr" orientation="right" tick={{ fontSize: 11, fill: "#2563eb" }} width={46} />
                <Tooltip />
                <Legend />
                <Area
                  yAxisId="gas"
                  type="monotone"
                  dataKey="biogas_m3h"
                  name="Biogas (m³/h)"
                  stroke="#10b981"
                  strokeWidth={2.2}
                  fill="url(#gasGrad)"
                />
                <Area
                  yAxisId="pwr"
                  type="monotone"
                  dataKey="power_kw"
                  name="Power (kW)"
                  stroke="#3b82f6"
                  strokeWidth={2.2}
                  fill="url(#pwrGrad)"
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="panel">
          <div className="panel-head">
            <div>
              <h3>Live Sensor Pulse (5s Interval)</h3>
              <p className="panel-sub">Methane (%) &amp; Digester Temperature (°C)</p>
            </div>
            <SourcePill source={source} simulate={d.simulate} />
          </div>
          <div className="chart-box">
            <ResponsiveContainer width="100%" height={260}>
              <LineChart data={d.sensor_pulse || []} margin={{ top: 10, right: 12, left: -12, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="time" tick={{ fontSize: 10, fill: "#64748b" }} minTickGap={20} />
                <YAxis domain={[0, 80]} tick={{ fontSize: 11, fill: "#64748b" }} width={46} />
                <Tooltip />
                <Legend />
                <Line
                  type="monotone"
                  dataKey="methane_pct"
                  name="Methane (%)"
                  stroke="#065f46"
                  strokeWidth={2.2}
                  dot={false}
                />
                <Line
                  type="monotone"
                  dataKey="temperature_c"
                  name="Temperature (°C)"
                  stroke="#14b8a6"
                  strokeWidth={2.2}
                  dot={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
    </>
  );
}

function Waste({ refreshKey, onDataChanged }) {
  const [form, setForm] = useState({ waste_type: "Food waste", quantity_kg: "", collected_on: todayISO() });
  const [filterType, setFilterType] = useState("All");
  const [feedback, setFeedback] = useState({ text: "", isError: false });
  const change = (e) => setForm({ ...form, [e.target.name]: e.target.value });

  return (
    <Load path="/waste" refreshKey={refreshKey}>
      {(rows, reload) => {
        const totalKg = rows.reduce((sum, r) => sum + Number(r.quantity_kg || 0), 0);
        const todayKg = rows
          .filter((r) => r.collected_on === todayISO())
          .reduce((sum, r) => sum + Number(r.quantity_kg || 0), 0);
        const byType = Object.entries(
          rows.reduce((acc, r) => {
            acc[r.waste_type] = (acc[r.waste_type] || 0) + Number(r.quantity_kg || 0);
            return acc;
          }, {})
        ).map(([type, kg]) => ({ type, kg: Number(kg.toFixed(2)) }));
        const topType = byType.slice().sort((a, b) => b.kg - a.kg)[0]?.type || "-";
        const filteredRows = filterType === "All" ? rows : rows.filter((r) => r.waste_type === filterType);

        return (
          <>
            <div className="section-header">
              <div>
                <h2>Waste Management</h2>
                <p className="section-sub">Log organic feedstock batches and monitor feedstock composition.</p>
              </div>
            </div>

            <div className="kpi-grid">
              <KpiCard title="Total Waste Logged" value={`${totalKg.toFixed(1)} kg`} subtitle={`${rows.length} total entries`} icon="waste" source={false} />
              <KpiCard title="Today's Feedstock" value={`${todayKg.toFixed(1)} kg`} subtitle={`Date: ${todayISO()}`} icon="flame" source={false} />
              <KpiCard title="Primary Feedstock" value={topType} subtitle="Highest cumulative mass" icon="gauge" source={false} />
            </div>

            <div className="two-col-wide">
              <div className="panel">
                <div className="panel-head">
                  <div>
                    <h3>Add Feedstock Batch</h3>
                    <p className="panel-sub">Record incoming waste fed to Digester AD-01</p>
                  </div>
                </div>
                <form
                  className="form-grid"
                  onSubmit={async (e) => {
                    e.preventDefault();
                    const { ok, data } = await send("/waste", "POST", form);
                    if (ok) {
                      setFeedback({ text: data.message || "Saved", isError: false });
                      setForm((prev) => ({ ...prev, quantity_kg: "" }));
                      reload();
                      onDataChanged?.();
                    } else {
                      setFeedback({ text: data.error || "Failed to save waste entry", isError: true });
                    }
                  }}
                >
                  <label>
                    Waste Type
                    <select name="waste_type" value={form.waste_type} onChange={change}>
                      {["Food waste", "Vegetable peels", "Cow dung", "Garden waste", "Agricultural residue"].map((t) => (
                        <option key={t}>{t}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Quantity (kg)
                    <input
                      name="quantity_kg"
                      type="number"
                      min="0.01"
                      step="0.01"
                      placeholder="e.g. 25"
                      value={form.quantity_kg}
                      onChange={change}
                      required
                    />
                  </label>
                  <label>
                    Collection Date
                    <input name="collected_on" type="date" value={form.collected_on} onChange={change} required />
                  </label>
                  <div className="form-actions">
                    <button type="submit" className="btn-primary">
                      Add Waste Batch
                    </button>
                  </div>
                </form>
                {feedback.text && (
                  <p className={`feedback ${feedback.isError ? "error" : "success"}`}>{feedback.text}</p>
                )}
              </div>

              <div className="panel">
                <div className="panel-head">
                  <div>
                    <h3>Feedstock Composition (kg)</h3>
                    <p className="panel-sub">Cumulative input breakdown by source</p>
                  </div>
                </div>
                <div className="chart-box">
                  <ResponsiveContainer width="100%" height={200}>
                    <BarChart data={byType} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="type" tick={{ fontSize: 11, fill: "#64748b" }} />
                      <YAxis tick={{ fontSize: 11, fill: "#64748b" }} />
                      <Tooltip formatter={(v) => [`${v} kg`, "Mass"]} />
                      <Bar dataKey="kg" fill="#059669" radius={[6, 6, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            </div>

            <div className="panel">
              <div className="panel-head">
                <div>
                  <h3>Feedstock Ledger</h3>
                  <p className="panel-sub">Showing {filteredRows.length} of {rows.length} entries</p>
                </div>
                <select value={filterType} onChange={(e) => setFilterType(e.target.value)} aria-label="Filter waste type">
                  <option value="All">All Types</option>
                  {["Food waste", "Vegetable peels", "Cow dung", "Garden waste", "Agricultural residue"].map((t) => (
                    <option key={t}>{t}</option>
                  ))}
                </select>
              </div>
              <Table
                rows={filteredRows}
                action={(row) => (
                  <button
                    className="btn-ghost-danger"
                    title="Delete record"
                    onClick={async () => {
                      const { ok, data } = await send(`/waste/${row.id}`, "DELETE");
                      if (ok) {
                        setFeedback({ text: "Entry deleted", isError: false });
                        reload();
                        onDataChanged?.();
                      } else {
                        setFeedback({ text: data.error || "Delete failed", isError: true });
                      }
                    }}
                  >
                    <Icon name="trash" size={14} /> Delete
                  </button>
                )}
              />
            </div>
          </>
        );
      }}
    </Load>
  );
}

function Sensors({ refreshKey, onDataChanged }) {
  const [manual, setManual] = useState({
    temperature_c: "37.2",
    pressure_kpa: "4.5",
    gas_flow_lpm: "3.8",
    methane_pct: "63.0",
  });
  const [msg, setMsg] = useState({ text: "", isError: false });

  return (
    <Load path="/sensors/latest" refreshKey={refreshKey}>
      {({ connected, reading: r, history = [] }, reload) => {
        const pulseData = history
          .slice()
          .reverse()
          .map((h) => ({
            time: String(h.recorded_at || "").split(" ")[1] || h.recorded_at,
            temperature_c: h.temperature_c,
            pressure_kpa: h.pressure_kpa,
            gas_flow_lpm: h.gas_flow_lpm,
            methane_pct: h.methane_pct,
          }));

        return (
          <>
            <div className="section-header">
              <div>
                <h2>Sensor Monitoring</h2>
                <p className="section-sub">
                  ESP32 &amp; simulator live telemetry stream ·{" "}
                  <b className={connected ? "success" : "error"}>
                    {connected ? "Connected" : "Disconnected"}
                  </b>
                  {r?.recorded_at && ` · Last reading: ${r.recorded_at}`}
                </p>
              </div>
              {r && <SourcePill source={r.source} simulate={r.source === "simulated"} />}
            </div>

            {r && (
              <div className="kpi-grid">
                <KpiCard title="Digester Temperature" value={`${r.temperature_c} °C`} subtitle="Safe range: 25–40 °C" icon="thermometer" source={r.source} />
                <KpiCard title="Gas Pressure" value={`${r.pressure_kpa} kPa`} subtitle="Safe range: 0–8 kPa" icon="gauge" source={r.source} />
                <KpiCard title="Gas Flow Rate" value={`${r.gas_flow_lpm} L/min`} subtitle="Safe range: 1–20 L/min" icon="flame" source={r.source} />
                <KpiCard title="Methane Purity (CH₄)" value={`${Number(r.methane_pct ?? 62).toFixed(1)}%`} subtitle="Target: 50–75%" icon="pulse" source={r.source} />
                <KpiCard title="CHP Power Output" value={`${Number(r.power_kw ?? 0).toFixed(2)} kW`} subtitle="Derived generator load" icon="bolt" source={r.source} />
              </div>
            )}

            <div className="two-col-wide">
              <div className="panel">
                <div className="panel-head">
                  <div>
                    <h3>Live Multi-Sensor Trend</h3>
                    <p className="panel-sub">Last {pulseData.length} readings from MySQL telemetry</p>
                  </div>
                </div>
                <div className="chart-box">
                  <ResponsiveContainer width="100%" height={240}>
                    <LineChart data={pulseData} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="time" tick={{ fontSize: 10, fill: "#64748b" }} minTickGap={18} />
                      <YAxis tick={{ fontSize: 11, fill: "#64748b" }} />
                      <Tooltip />
                      <Legend />
                      <Line type="monotone" dataKey="temperature_c" name="Temp (°C)" stroke="#ef4444" strokeWidth={2} dot={false} />
                      <Line type="monotone" dataKey="methane_pct" name="CH₄ (%)" stroke="#059669" strokeWidth={2} dot={false} />
                      <Line type="monotone" dataKey="pressure_kpa" name="Pressure (kPa)" stroke="#3b82f6" strokeWidth={2} dot={false} />
                      <Line type="monotone" dataKey="gas_flow_lpm" name="Flow (L/min)" stroke="#f59e0b" strokeWidth={2} dot={false} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div className="panel">
                <div className="panel-head">
                  <div>
                    <h3>Send Test ESP32 Reading</h3>
                    <p className="panel-sub">Test <code>/api/sensor-data</code> ingestion &amp; alert triggers</p>
                  </div>
                </div>
                <form
                  className="form-grid"
                  onSubmit={async (e) => {
                    e.preventDefault();
                    const { ok, data } = await send("/sensor-data", "POST", {
                      temperature_c: manual.temperature_c,
                      pressure_kpa: manual.pressure_kpa,
                      gas_flow_lpm: manual.gas_flow_lpm,
                      methane_pct: manual.methane_pct,
                      source: "esp32",
                    });
                    if (ok) {
                      setMsg({ text: "ESP32 payload recorded", isError: false });
                      reload();
                      onDataChanged?.();
                    } else {
                      setMsg({ text: data.error || "Invalid reading", isError: true });
                    }
                  }}
                >
                  <label>
                    Temperature (°C)
                    <input type="number" step="0.1" value={manual.temperature_c} onChange={(e) => setManual({ ...manual, temperature_c: e.target.value })} required />
                  </label>
                  <label>
                    Pressure (kPa)
                    <input type="number" step="0.1" value={manual.pressure_kpa} onChange={(e) => setManual({ ...manual, pressure_kpa: e.target.value })} required />
                  </label>
                  <label>
                    Gas Flow (L/min)
                    <input type="number" step="0.1" value={manual.gas_flow_lpm} onChange={(e) => setManual({ ...manual, gas_flow_lpm: e.target.value })} required />
                  </label>
                  <label>
                    Methane (%)
                    <input type="number" step="0.1" value={manual.methane_pct} onChange={(e) => setManual({ ...manual, methane_pct: e.target.value })} required />
                  </label>
                  <div className="form-actions">
                    <button type="submit" className="btn-primary">
                      Push Sensor Reading
                    </button>
                  </div>
                </form>
                {msg.text && <p className={`feedback ${msg.isError ? "error" : "success"}`}>{msg.text}</p>}
              </div>
            </div>

            <div className="panel">
              <div className="panel-head">
                <div>
                  <h3>Recent Sensor Log</h3>
                  <p className="panel-sub">Latest 20 telemetry packets stored in MySQL</p>
                </div>
              </div>
              <Table rows={history} />
            </div>
          </>
        );
      }}
    </Load>
  );
}

function ProductionPage({ title, subtitle, path, unit, fieldName, dateField, icon, refreshKey, onDataChanged }) {
  const [value, setValue] = useState("");
  const [day, setDay] = useState(todayISO());
  const [feedback, setFeedback] = useState({ text: "", isError: false });

  return (
    <Load path={path} refreshKey={refreshKey}>
      {(rows, reload) => {
        const total = rows.reduce((s, r) => s + Number(r.value || 0), 0);
        const latest = rows[rows.length - 1];
        const avg = rows.length ? total / rows.length : 0;
        const peak = rows.reduce((m, r) => Math.max(m, Number(r.value || 0)), 0);

        return (
          <>
            <div className="section-header">
              <div>
                <h2>{title}</h2>
                <p className="section-sub">{subtitle}</p>
              </div>
            </div>

            <div className="kpi-grid">
              <KpiCard title={`Cumulative ${title}`} value={`${total.toFixed(2)} ${unit}`} subtitle={`${rows.length} days recorded`} icon={icon} source={false} />
              <KpiCard title="Latest Daily Output" value={`${Number(latest?.value ?? 0).toFixed(2)} ${unit}`} subtitle={latest ? `Date: ${latest.day}` : "No data"} icon="pulse" source={false} />
              <KpiCard title="Daily Average" value={`${avg.toFixed(2)} ${unit}`} subtitle="Mean across recorded days" icon="gauge" source={false} />
              <KpiCard title="Peak Daily Output" value={`${peak.toFixed(2)} ${unit}`} subtitle="Highest recorded day" icon="flame" source={false} />
            </div>

            <div className="two-col-wide">
              <div className="panel">
                <div className="panel-head">
                  <div>
                    <h3>7-Day Output Trend</h3>
                    <p className="panel-sub">Daily {title.toLowerCase()} ({unit})</p>
                  </div>
                </div>
                <div className="chart-box">
                  <ResponsiveContainer width="100%" height={250}>
                    <BarChart data={rows.slice(-14)} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="day" tick={{ fontSize: 11, fill: "#64748b" }} />
                      <YAxis unit={` ${unit}`} width={76} tick={{ fontSize: 11, fill: "#64748b" }} />
                      <Tooltip formatter={(v) => [`${v} ${unit}`, title]} />
                      <Bar dataKey="value" fill="#059669" radius={[6, 6, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div className="panel">
                <div className="panel-head">
                  <div>
                    <h3>Record / Update Daily Total</h3>
                    <p className="panel-sub">Save or update daily {unit} value for a date</p>
                  </div>
                </div>
                <form
                  className="form-grid"
                  onSubmit={async (e) => {
                    e.preventDefault();
                    const { ok, data } = await send(path, "POST", {
                      [fieldName]: value,
                      [dateField]: day,
                    });
                    if (ok) {
                      setFeedback({ text: data.message || "Saved", isError: false });
                      setValue("");
                      reload();
                      onDataChanged?.();
                    } else {
                      setFeedback({ text: data.error || "Could not save record", isError: true });
                    }
                  }}
                >
                  <label>
                    Output ({unit})
                    <input
                      type="number"
                      min="0"
                      step="0.01"
                      placeholder={`Enter ${unit}`}
                      value={value}
                      onChange={(e) => setValue(e.target.value)}
                      required
                    />
                  </label>
                  <label>
                    Date
                    <input type="date" value={day} onChange={(e) => setDay(e.target.value)} required />
                  </label>
                  <div className="form-actions">
                    <button type="submit" className="btn-primary">
                      Save Daily Entry
                    </button>
                  </div>
                </form>
                {feedback.text && (
                  <p className={`feedback ${feedback.isError ? "error" : "success"}`}>{feedback.text}</p>
                )}
              </div>
            </div>

            <div className="panel">
              <div className="panel-head">
                <div>
                  <h3>Historical Daily Log</h3>
                  <p className="panel-sub">Chronological daily records ({unit})</p>
                </div>
              </div>
              <Table rows={rows.slice().reverse()} />
            </div>
          </>
        );
      }}
    </Load>
  );
}

const THRESHOLD_META = {
  temperature_c: { label: "Digester Temperature", unit: "°C" },
  pressure_kpa: { label: "Gas Pressure", unit: "kPa" },
  gas_flow_lpm: { label: "Gas Flow Rate", unit: "L/min" },
  methane_pct: { label: "Methane Purity (CH₄)", unit: "%" },
};

function ThresholdRow({ threshold, onSaved }) {
  const [minVal, setMinVal] = useState(String(threshold.min_value));
  const [maxVal, setMaxVal] = useState(String(threshold.max_value));
  const [status, setStatus] = useState({ text: "", isError: false });
  const meta = THRESHOLD_META[threshold.parameter] || { label: threshold.parameter, unit: "" };

  useEffect(() => {
    setMinVal(String(threshold.min_value));
    setMaxVal(String(threshold.max_value));
  }, [threshold.min_value, threshold.max_value]);

  const save = async (e) => {
    e.preventDefault();
    const { ok, data } = await send("/thresholds", "PUT", {
      parameter: threshold.parameter,
      min_value: minVal,
      max_value: maxVal,
    });
    if (ok) {
      setStatus({ text: "Saved", isError: false });
      onSaved();
    } else {
      setStatus({ text: data.error || "Minimum must be below maximum", isError: true });
    }
  };

  return (
    <form className="threshold-card" onSubmit={save}>
      <div className="threshold-head">
        <strong>{meta.label}</strong>
        <span className="note">{threshold.parameter} ({meta.unit})</span>
      </div>
      <div className="threshold-inputs">
        <label>
          Min ({meta.unit})
          <input type="number" step="0.01" value={minVal} onChange={(e) => setMinVal(e.target.value)} required />
        </label>
        <label>
          Max ({meta.unit})
          <input type="number" step="0.01" value={maxVal} onChange={(e) => setMaxVal(e.target.value)} required />
        </label>
        <button type="submit" className="btn-primary">
          Save Limits
        </button>
      </div>
      {status.text && <p className={`feedback ${status.isError ? "error" : "success"}`}>{status.text}</p>}
    </form>
  );
}

function Alerts({ refreshKey, onDataChanged }) {
  const [filter, setFilter] = useState("All");
  const [alertFeedback, setAlertFeedback] = useState({ text: "", isError: false });

  return (
    <>
      <div className="section-header">
        <div>
          <h2>Alerts &amp; Safety Thresholds</h2>
          <p className="section-sub">Acknowledge active alarms and configure safe operating bands.</p>
        </div>
      </div>

      <Load path="/alerts" refreshKey={refreshKey}>
        {(rows, reload) => {
          const openCount = rows.filter((r) => !r.is_resolved).length;
          const visible =
            filter === "Open"
              ? rows.filter((r) => !r.is_resolved)
              : filter === "Resolved"
              ? rows.filter((r) => r.is_resolved)
              : rows;

          return (
            <div className="panel">
              <div className="panel-head">
                <div>
                  <h3>System Alerts ({openCount} Open)</h3>
                  <p className="panel-sub">Automatically triggered when telemetry crosses limits or sensor disconnects</p>
                </div>
                <div className="row-actions">
                  <select value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter alerts">
                    <option value="All">All ({rows.length})</option>
                    <option value="Open">Open ({openCount})</option>
                    <option value="Resolved">Resolved ({rows.length - openCount})</option>
                  </select>
                  {openCount > 0 && (
                    <button
                      className="btn-secondary"
                      onClick={async () => {
                        const { ok, data } = await send("/alerts/resolve-all", "PUT");
                        if (ok) {
                          setAlertFeedback({ text: data.message || "All resolved", isError: false });
                          reload();
                          onDataChanged?.();
                        } else {
                          setAlertFeedback({ text: data.error || "Failed to resolve alerts", isError: true });
                        }
                      }}
                    >
                      <Icon name="check" size={14} /> Resolve All Open
                    </button>
                  )}
                </div>
              </div>
              {alertFeedback.text && (
                <p className={`feedback ${alertFeedback.isError ? "error" : "success"}`}>{alertFeedback.text}</p>
              )}
              <Table
                rows={visible}
                action={(r) =>
                  !r.is_resolved ? (
                    <button
                      className="btn-primary btn-sm"
                      onClick={async () => {
                        const { ok, data } = await send(`/alerts/${r.id}`, "PUT");
                        if (ok) {
                          setAlertFeedback({ text: "", isError: false });
                          reload();
                          onDataChanged?.();
                        } else {
                          setAlertFeedback({ text: data.error || "Could not resolve alert", isError: true });
                        }
                      }}
                    >
                      Resolve
                    </button>
                  ) : (
                    <span className="note">Done</span>
                  )
                }
              />
            </div>
          );
        }}
      </Load>

      <div className="panel">
        <div className="panel-head">
          <div>
            <h3>Safe Operating Limits</h3>
            <p className="panel-sub">Thresholds monitored on every ESP32 and simulator reading</p>
          </div>
        </div>
        <Load path="/thresholds" refreshKey={refreshKey}>
          {(rows, reload) => (
            <div className="thresholds-grid">
              {rows.map((t) => (
                <ThresholdRow
                  key={t.parameter}
                  threshold={t}
                  onSaved={() => {
                    reload();
                    onDataChanged?.();
                  }}
                />
              ))}
            </div>
          )}
        </Load>
      </div>
    </>
  );
}

function Reports({ refreshKey }) {
  const [type, setType] = useState("daily");

  return (
    <Load path={`/reports?type=${type}`} refreshKey={refreshKey}>
      {(rows) => {
        const totals = rows.reduce(
          (acc, r) => ({
            waste: acc.waste + Number(r.waste_kg || 0),
            biogas: acc.biogas + Number(r.biogas_m3 || 0),
            energy: acc.energy + Number(r.energy_kwh || 0),
          }),
          { waste: 0, biogas: 0, energy: 0 }
        );
        const yieldRatio = totals.waste > 0 ? totals.biogas / totals.waste : 0;

        return (
          <>
            <div className="section-header">
              <div>
                <h2>Reports &amp; Export</h2>
                <p className="section-sub">Combined waste intake, biogas generation, and power conversion summary.</p>
              </div>
              <div className="row-actions">
                <select value={type} onChange={(e) => setType(e.target.value)} aria-label="Report period">
                  <option value="daily">Daily Breakdown</option>
                  <option value="monthly">Monthly Summary</option>
                </select>
                <a className="btn-primary button-link" href={`${API}/reports/download?type=${type}`} download>
                  <Icon name="download" size={15} /> Download CSV
                </a>
              </div>
            </div>

            <div className="kpi-grid">
              <KpiCard title="Period Waste Intake" value={`${totals.waste.toFixed(1)} kg`} subtitle={`${rows.length} ${type} periods`} icon="waste" source={false} />
              <KpiCard title="Period Biogas Yield" value={`${totals.biogas.toFixed(2)} m³`} subtitle={`Yield ratio: ${yieldRatio.toFixed(2)} m³/kg`} icon="flame" source={false} />
              <KpiCard title="Period Electricity" value={`${totals.energy.toFixed(2)} kWh`} subtitle="Total CHP energy generated" icon="bolt" source={false} />
            </div>

            <div className="panel">
              <div className="panel-head">
                <div>
                  <h3>Combined Production Comparison</h3>
                  <p className="panel-sub">Biogas (m³) and Electricity (kWh) per {type === "monthly" ? "month" : "day"}</p>
                </div>
              </div>
              <div className="chart-box">
                <ResponsiveContainer width="100%" height={240}>
                  <BarChart data={rows.slice().reverse()} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="period" tick={{ fontSize: 11, fill: "#64748b" }} />
                    <YAxis tick={{ fontSize: 11, fill: "#64748b" }} />
                    <Tooltip />
                    <Legend />
                    <Bar dataKey="biogas_m3" name="Biogas (m³)" fill="#059669" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="energy_kwh" name="Energy (kWh)" fill="#3b82f6" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="panel">
              <div className="panel-head">
                <div>
                  <h3>Summary Table ({type === "monthly" ? "Monthly" : "Daily"})</h3>
                  <p className="panel-sub">Exportable to CSV with exact column totals</p>
                </div>
              </div>
              <Table rows={rows} />
            </div>
          </>
        );
      }}
    </Load>
  );
}

const NAV_ITEMS = [
  { id: "Dashboard", icon: "dashboard" },
  { id: "Waste Management", icon: "waste" },
  { id: "Sensor Monitoring", icon: "pulse" },
  { id: "Biogas Production", icon: "flame" },
  { id: "Electricity Generation", icon: "bolt" },
  { id: "Alerts", icon: "alert" },
  { id: "Reports", icon: "report" },
];

export default function App() {
  const [page, setPage] = useState("Dashboard");
  const [refreshTick, setRefreshTick] = useState(0);
  const { data: dashData, error: dashError, load: reloadDash, lastUpdated } = useData("/dashboard", refreshTick);

  const triggerGlobalRefresh = () => {
    setRefreshTick((t) => t + 1);
    reloadDash();
  };

  const openAlerts = dashData?.open_alerts ?? 0;
  const isSimulated = dashData?.simulate ?? true;
  const badgeText = dashError
    ? "Backend Offline"
    : isSimulated
    ? "Simulated Data (5s)"
    : dashData?.connected
    ? "ESP32 Live (5s)"
    : "Telemetry Idle";

  const mainContent = useMemo(() => {
    switch (page) {
      case "Dashboard":
        return dashData ? (
          <Dashboard dashData={dashData} />
        ) : dashError ? null : (
          <p className="loading-state">Loading dashboard telemetry...</p>
        );
      case "Waste Management":
        return <Waste refreshKey={refreshTick} onDataChanged={reloadDash} />;
      case "Sensor Monitoring":
        return <Sensors refreshKey={refreshTick} onDataChanged={reloadDash} />;
      case "Biogas Production":
        return (
          <ProductionPage
            key="biogas"
            title="Biogas Production"
            subtitle="Daily anaerobic digester methane yield and historical production trends."
            path="/biogas"
            unit="m³"
            fieldName="volume_m3"
            dateField="produced_on"
            icon="flame"
            refreshKey={refreshTick}
            onDataChanged={reloadDash}
          />
        );
      case "Electricity Generation":
        return (
          <ProductionPage
            key="electricity"
            title="Electricity Generation"
            subtitle="Daily CHP generator energy output and cumulative power conversion."
            path="/electricity"
            unit="kWh"
            fieldName="energy_kwh"
            dateField="generated_on"
            icon="bolt"
            refreshKey={refreshTick}
            onDataChanged={reloadDash}
          />
        );
      case "Alerts":
        return <Alerts refreshKey={refreshTick} onDataChanged={reloadDash} />;
      case "Reports":
        return <Reports refreshKey={refreshTick} />;
      default:
        return null;
    }
  }, [page, dashData, dashError, refreshTick, reloadDash]);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-logo">
            <Icon name="globe" size={22} />
          </div>
          <div>
            <h1>BIOENERGY</h1>
            <p>Smart Biogas &amp; Power</p>
          </div>
        </div>

        <nav className="nav-list" aria-label="Primary Navigation">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              className={`nav-item ${page === item.id ? "active" : ""}`}
              onClick={() => setPage(item.id)}
            >
              <span className="nav-left">
                <Icon name={item.icon} size={17} />
                <span>{item.id}</span>
              </span>
              {item.id === "Alerts" && openAlerts > 0 && (
                <span className="nav-badge">{openAlerts}</span>
              )}
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div>Digester Unit: AD-01</div>
          <div>Auto-poll: Every 5s</div>
        </div>
      </aside>

      <div className="content-area">
        <header className="topbar">
          <div>
            <div className="topbar-title">BIOENERGY MONITOR</div>
            <div className="topbar-sub">Smart Biogas Generation and Power Monitoring System</div>
          </div>
          <div className="topbar-controls">
            <span className={`mode-pill ${dashError ? "offline" : isSimulated ? "sim" : "live"}`}>
              <span className="dot" />
              {badgeText}
            </span>
            <span className="updated-text">Updated: {formatTime(lastUpdated)}</span>
            <button className="btn-primary refresh-btn" onClick={triggerGlobalRefresh}>
              <Icon name="refresh" size={14} /> Refresh
            </button>
          </div>
        </header>

        <main className="main-canvas">
          {dashError ? (
            <div className="banner banner-error">
              <span>
                <Icon name="alert" size={16} /> {dashError} Retrying every 5 seconds.
              </span>
              <button className="btn-outline-danger" onClick={triggerGlobalRefresh}>
                Retry API
              </button>
            </div>
          ) : (
            <div className="banner banner-info">
              <span>
                <Icon name="flask" size={15} />{" "}
                <strong>Live Backend Active:</strong>{" "}
                {isSimulated
                  ? "Values marked Simulated Data are live-generated by Flask & persisted to MySQL every 5 seconds."
                  : "Connected to live MySQL telemetry & ESP32 sensor stream refreshing every 5 seconds."}
              </span>
            </div>
          )}

          {mainContent}
        </main>
      </div>
    </div>
  );
}
