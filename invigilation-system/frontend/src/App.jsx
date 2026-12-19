import React, { useEffect, useMemo, useState } from "react";
import * as api from "./api.js";

let uid = 0;
const nid = (p) => `${p}${++uid}`;
const YEARS = ["I", "II", "III", "IV"];
const fmtDate = (d) =>
  new Date(d + "T00:00:00").toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", year: "numeric" });

function defaultSessions() {
  return [
    { id: nid("se"), name: "Morning", slots: [
      { id: nid("sl"), name: "Slot 1", start: "09:30", end: "10:30", required: 6, venue: "" },
      { id: nid("sl"), name: "Slot 2", start: "11:00", end: "12:00", required: 6, venue: "" } ] },
    { id: nid("se"), name: "Afternoon", slots: [
      { id: nid("sl"), name: "Slot 3", start: "13:30", end: "14:30", required: 6, venue: "" },
      { id: nid("sl"), name: "Slot 4", start: "15:00", end: "16:00", required: 6, venue: "" } ] },
  ];
}

function examToSetup(exam) {
  const dates = [];
  for (const s of exam.slots) {
    let d = dates.find((x) => x.date === s.date);
    if (!d) dates.push((d = { id: nid("d"), date: s.date, sessions: [] }));
    let se = d.sessions.find((x) => x.name === s.session);
    if (!se) d.sessions.push((se = { id: nid("se"), name: s.session, slots: [] }));
    se.slots.push({ id: s.slot_id, name: s.name, start: s.start, end: s.end,
      required: s.requirements.Invigilator ?? 0, venue: s.venue });
  }
  return { exam_id: exam.exam_id, name: exam.name, year: exam.year, dates };
}

function setupToExam(setup, department) {
  const slots = [];
  for (const d of setup.dates)
    for (const se of d.sessions)
      for (const sl of se.slots)
        slots.push({ slot_id: sl.id, date: d.date, session: se.name, name: sl.name, start: sl.start,
          end: sl.end, requirements: { Invigilator: Number(sl.required) || 0 }, venue: sl.venue });
  return { exam_id: setup.exam_id, name: setup.name, year: setup.year, department, slots };
}

export default function App() {
  const [tab, setTab] = useState("setup");
  const [base, setBase] = useState(null); // { department, faculty, timetable }
  const [setup, setSetup] = useState(null);
  const [result, setResult] = useState(null);
  const [assignments, setAssignments] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [seed, setSeed] = useState(42);

  useEffect(() => {
    api.getDemo().then((d) => {
      setBase({ department: d.department, faculty: d.faculty, timetable: d.timetable });
      setSetup(examToSetup(d.exams[0]));
    }).catch((e) => setError(e.message));
  }, []);

  const request = () => ({ ...base, exams: [setupToExam(setup, base.department)], seed });

  async function run(keepLocked) {
    setBusy(true); setError("");
    try {
      const locked = keepLocked ? assignments.filter((a) => a.locked) : [];
      const r = await api.allocate({ ...request(), locked });
      setResult(r); setAssignments(r.assignments); setTab("result");
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }

  async function revalidate(next) {
    setAssignments(next); setBusy(true); setError("");
    try {
      setResult(await api.validate({ ...request(), assignments: next }));
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }

  async function downloadExcel(opts) {
    setBusy(true); setError("");
    try {
      return await api.exportExcel({ ...request(), assignments, program: opts.program || null,
        venue: opts.venue || null }, opts.file);
    } catch (e) { setError(e.message); return null; } finally { setBusy(false); }
  }

  if (!base || !setup) {
    return <div className="loading">{error ? <div className="error">{error}</div> : "Loading…"}</div>;
  }

  return (
    <div className="app">
      <header className="top">
        <div className="brand">
          <div className="logo">SI</div>
          <div>
            <h1>Smart Invigilation</h1>
            <span className="sub">{base.department} department · duty allocation</span>
          </div>
        </div>
        <span className="demo-badge" title="Real Excel upload is added once the sample files are reviewed">
          Demo data
        </span>
      </header>

      <nav className="tabs">
        {[["setup", "1 · Exam setup"], ["faculty", "2 · Faculty & timetables"], ["result", "3 · Allocation"]].map(([k, l]) => (
          <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)} disabled={k === "result" && !result}>
            {l}
          </button>
        ))}
      </nav>

      {error && <pre className="error">{error}</pre>}

      <main>
        {tab === "setup" && <ExamSetup setup={setup} setSetup={setSetup} seed={seed} setSeed={setSeed}
          onRun={() => run(false)} busy={busy} />}
        {tab === "faculty" && <FacultyView base={base} setBase={setBase} year={setup.year} />}
        {tab === "result" && result && <ResultView result={result} base={base} assignments={assignments}
          onChange={revalidate} onRegenerate={() => run(true)} onDownload={downloadExcel} busy={busy} />}
      </main>
    </div>
  );
}

/* ---------------- Exam setup ---------------- */

function ExamSetup({ setup, setSetup, seed, setSeed, onRun, busy }) {
  const upd = (fn) => setSetup((s) => { const c = structuredClone(s); fn(c); return c; });
  const total = setup.dates.reduce((a, d) => a + d.sessions.reduce((b, se) =>
    b + se.slots.reduce((c, sl) => c + (Number(sl.required) || 0), 0), 0), 0);

  return (
    <section>
      <div className="card grid4">
        <label>Examination name<input value={setup.name} onChange={(e) => upd((s) => (s.name = e.target.value))} /></label>
        <label>Year writing the exam
          <select value={setup.year} onChange={(e) => upd((s) => (s.year = e.target.value))}>
            {YEARS.map((y) => <option key={y} value={y}>{y} Year</option>)}
          </select>
        </label>
        <label>Random seed<input type="number" value={seed} onChange={(e) => setSeed(Number(e.target.value))} /></label>
        <div className="stat-inline"><b>{total}</b><span>invigilators needed in total</span></div>
      </div>
      <p className="hint">
        Classes of the <b>{setup.year} year</b> are treated as cancelled during exam sessions, so their teachers are
        chosen first. Others are used only when they're free, with a 30-minute gap from any class, and get at
        most one duty per session.
      </p>

      {setup.dates.map((d, di) => (
        <div className="card date-card" key={d.id}>
          <div className="row between">
            <label className="inline">Date
              <input type="date" value={d.date} onChange={(e) => upd((s) => (s.dates[di].date = e.target.value))} />
            </label>
            <span className="muted">{d.date && fmtDate(d.date)}</span>
            <div className="row">
              <button className="ghost" onClick={() => upd((s) => s.dates[di].sessions.push({ id: nid("se"), name: "Session", slots: [] }))}>+ Session</button>
              <button className="ghost danger" onClick={() => upd((s) => s.dates.splice(di, 1))}>Remove date</button>
            </div>
          </div>
          {d.sessions.map((se, si) => (
            <div className="session" key={se.id}>
              <div className="row between">
                <input className="session-name" value={se.name}
                  onChange={(e) => upd((s) => (s.dates[di].sessions[si].name = e.target.value))} />
                <div className="row">
                  <button className="ghost" onClick={() => upd((s) => s.dates[di].sessions[si].slots.push(
                    { id: nid("sl"), name: `Slot ${se.slots.length + 1}`, start: "09:00", end: "10:00", required: 1, venue: "" }))}>+ Slot</button>
                  <button className="ghost danger" onClick={() => upd((s) => s.dates[di].sessions.splice(si, 1))}>Remove</button>
                </div>
              </div>
              <table className="slots">
                <thead><tr><th>Slot</th><th>Start</th><th>End</th><th>Invigilators</th><th>Venue (from Exam Cell)</th><th /></tr></thead>
                <tbody>
                  {se.slots.map((sl, li) => {
                    const set = (k) => (e) => upd((s) => (s.dates[di].sessions[si].slots[li][k] = e.target.value));
                    return (
                      <tr key={sl.id}>
                        <td><input value={sl.name} onChange={set("name")} /></td>
                        <td><input type="time" value={sl.start} onChange={set("start")} /></td>
                        <td><input type="time" value={sl.end} onChange={set("end")} /></td>
                        <td><input type="number" min="0" value={sl.required} onChange={set("required")} /></td>
                        <td><input value={sl.venue} onChange={set("venue")} /></td>
                        <td><button className="icon" title="Remove slot" onClick={() => upd((s) => s.dates[di].sessions[si].slots.splice(li, 1))}>✕</button></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ))}
        </div>
      ))}

      <div className="row between">
        <button className="ghost" onClick={() => upd((s) => {
          const last = s.dates[s.dates.length - 1]?.date;
          const next = last ? new Date(new Date(last + "T00:00:00").getTime() + 864e5).toISOString().slice(0, 10) : "";
          s.dates.push({ id: nid("d"), date: next, sessions: defaultSessions() });
        })}>+ Add exam date</button>
        <button className="primary" disabled={busy} onClick={onRun}>{busy ? "Allocating…" : "Allocate duties →"}</button>
      </div>
    </section>
  );
}

/* ---------------- Faculty ---------------- */

function FacultyView({ base, setBase, year }) {
  const [q, setQ] = useState("");
  const stats = useMemo(() => {
    const m = {};
    for (const p of base.timetable) {
      const s = (m[p.emp_code] ??= { years: new Set(), periods: 0 });
      s.years.add(p.year); s.periods++;
    }
    return m;
  }, [base.timetable]);
  const rows = base.faculty.filter((f) => (f.name + f.emp_code).toLowerCase().includes(q.toLowerCase()));
  const toggle = (code) => setBase((b) => ({ ...b, faculty: b.faculty.map((f) => f.emp_code === code ? { ...f, exempt: !f.exempt } : f) }));

  return (
    <section className="card">
      <div className="row between">
        <h2>Faculty ({base.faculty.length})</h2>
        <input className="search" placeholder="Search name or code…" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <p className="hint">Excel upload for the faculty list and timetables comes once your sample files are reviewed.
        For now this is labelled demo data. Click a checkbox to change someone's exemption.</p>
      <table className="data">
        <thead><tr><th>Code</th><th>Name</th><th>Dept</th><th>Teaches</th><th>Periods/week</th><th>Prev. duties</th><th>Exempt</th><th>Timetable</th></tr></thead>
        <tbody>
          {rows.map((f) => {
            const s = stats[f.emp_code];
            const yrs = s ? [...s.years].sort() : [];
            return (
              <tr key={f.emp_code} className={f.department !== base.department ? "dim" : ""}>
                <td className="mono">{f.emp_code}</td>
                <td>{f.name}</td>
                <td>{f.department}</td>
                <td>{yrs.map((y) => <span key={y} className={`pill ${y === year ? "pill-hi" : ""}`}>{y}</span>)}</td>
                <td>{s?.periods ?? 0}</td>
                <td>{f.previous_duties}</td>
                <td><input type="checkbox" checked={f.exempt} onChange={() => toggle(f.emp_code)} /></td>
                <td>{s ? <span className="ok">OK</span> : <span className="warn">Missing</span>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}

/* ---------------- Result ---------------- */

function ResultView({ result, base, assignments, onChange, onRegenerate, onDownload, busy }) {
  const [view, setView] = useState("slot");
  const [exp, setExp] = useState({ program: "", venue: "", file: null });
  const [expReport, setExpReport] = useState(null);
  const names = useMemo(() => Object.fromEntries(base.faculty.map((f) => [f.emp_code, f.name])), [base.faculty]);
  const stat = useMemo(() => Object.fromEntries(result.faculty.map((f) => [f.emp_code, f])), [result.faculty]);
  const issueMap = useMemo(() => {
    const m = {};
    for (const i of result.issues) m[`${i.slot_id}|${i.emp_code}`] = i;
    return m;
  }, [result.issues]);
  const year = result.slots[0]?.year;

  const remove = (a) => onChange(assignments.filter((x) => x !== a));
  const toggleLock = (a) => onChange(assignments.map((x) => (x === a ? { ...x, locked: !x.locked } : x)));
  const add = (slot, code) => code && onChange([...assignments,
    { exam_id: slot.exam_id, slot_id: slot.slot_id, emp_code: code, role: "Invigilator", locked: false, source: "manual" }]);

  const byDate = {};
  for (const s of result.slots) (byDate[s.date] ??= []).push(s);
  const errors = result.issues.filter((i) => i.errors.length).length;

  return (
    <section>
      <div className="cards">
        <Stat label="Required" value={result.total_required} />
        <Stat label="Allocated" value={result.total_filled} tone="good" />
        <Stat label="Shortage" value={result.total_shortage} tone={result.total_shortage ? "bad" : "good"} />
        <Stat label="Clash check" value={errors ? `${errors} problem${errors > 1 ? "s" : ""}` : "Passed"} tone={errors ? "bad" : "good"} />
      </div>
      {result.warnings.map((w) => <div key={w} className="notice">{w}</div>)}

      <div className="card export">
        <div className="export-head">
          <b>Download duty list (Excel)</b>
          <span className="muted">Fills your prescribed template. Downloads are blocked while any duty clashes.</span>
        </div>
        <div className="row export-row">
          <label>Program (footer)<input placeholder="Keep template value" value={exp.program}
            onChange={(e) => setExp({ ...exp, program: e.target.value })} /></label>
          <label>Reporting venue<input placeholder="From slot venues" value={exp.venue}
            onChange={(e) => setExp({ ...exp, venue: e.target.value })} /></label>
          <label>Template<input type="file" accept=".xlsx"
            onChange={(e) => setExp({ ...exp, file: e.target.files[0] || null })} />
            <span className="tiny">{exp.file ? exp.file.name : "Built-in: I B.Tech duty list"}</span></label>
          <button className="primary" disabled={busy || errors > 0}
            onClick={async () => setExpReport(await onDownload(exp))}>⬇ Download Excel</button>
        </div>
        {expReport && <div className="export-ok">✓ {expReport.checks?.join(" · ")}
          {expReport.shortage > 0 && <span className="warn"> · {expReport.shortage} place(s) still unfilled</span>}</div>}
      </div>

      <div className="row between toolbar">
        <div className="seg">
          {[["slot", "Slot-wise"], ["faculty", "Faculty-wise"], ["shortage", `Shortage (${result.slots.filter((s) => s.shortage).length})`]].map(([k, l]) => (
            <button key={k} className={view === k ? "on" : ""} onClick={() => setView(k)}>{l}</button>
          ))}
        </div>
        <button className="ghost" disabled={busy} onClick={onRegenerate} title="Locked duties are kept">↻ Regenerate (keep locked)</button>
      </div>

      {view === "slot" && Object.entries(byDate).map(([date, slots]) => (
        <div key={date}>
          <h3 className="date-h">{fmtDate(date)}</h3>
          <div className="slot-grid">
            {slots.map((s) => {
              const mine = assignments.filter((a) => a.slot_id === s.slot_id && a.exam_id === s.exam_id);
              const req = Object.values(s.required).reduce((a, b) => a + b, 0);
              return (
                <div key={s.slot_id} className={`card slot-card ${s.shortage ? "short" : ""}`}>
                  <div className="row between">
                    <div><b>{s.session} · {s.name || s.slot_id}</b><div className="muted">{s.start}–{s.end}{s.venue && ` · ${s.venue}`}</div></div>
                    <span className={`count ${s.shortage ? "bad" : "good"}`}>{mine.length}/{req}</span>
                  </div>
                  <ul className="people">
                    {mine.map((a) => {
                      const iss = issueMap[`${a.slot_id}|${a.emp_code}`];
                      const yearFac = stat[a.emp_code]?.teaches_years.includes(year);
                      return (
                        <li key={a.emp_code} className={iss?.errors.length ? "has-err" : ""}>
                          <span>{names[a.emp_code]} {yearFac && <span className="pill pill-hi" title={`Teaches ${year} year`}>{year}</span>}
                            {a.source === "manual" && <span className="pill">manual</span>}</span>
                          <span className="row">
                            <button className={`icon ${a.locked ? "locked" : ""}`} title={a.locked ? "Unlock" : "Lock"} onClick={() => toggleLock(a)}>{a.locked ? "🔒" : "🔓"}</button>
                            <button className="icon" title="Remove" onClick={() => remove(a)}>✕</button>
                          </span>
                          {iss && <div className="iss">{[...iss.errors, ...iss.warnings].join(" · ")}</div>}
                        </li>
                      );
                    })}
                  </ul>
                  <select className="add" value="" onChange={(e) => add(s, e.target.value)}>
                    <option value="">+ Add eligible faculty ({s.alternates.length})</option>
                    {s.alternates.map((c) => <option key={c} value={c}>{names[c]} — {stat[c]?.current_duties ?? 0} duties</option>)}
                  </select>
                  {s.rejected.length > 0 && (
                    <details><summary>{s.rejected.length} not eligible, and why</summary>
                      <ul className="reasons">{s.rejected.map((r) => <li key={r.emp_code}><b>{r.name}</b>: {r.reasons.join("; ")}</li>)}</ul>
                    </details>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      ))}

      {view === "faculty" && (
        <div className="card">
          <table className="data">
            <thead><tr><th>Name</th><th>Teaches</th><th>Periods/week</th><th>Previous</th><th>This exam</th><th>Duties</th></tr></thead>
            <tbody>
              {[...result.faculty].sort((a, b) => b.current_duties - a.current_duties || a.name.localeCompare(b.name)).map((f) => {
                const duties = assignments.filter((a) => a.emp_code === f.emp_code)
                  .map((a) => result.slots.find((s) => s.slot_id === a.slot_id)).filter(Boolean);
                return (
                  <tr key={f.emp_code}>
                    <td>{f.name}{f.exempt && <span className="pill">exempt</span>}{f.timetable_status !== "ok" && <span className="pill warn-pill">timetable {f.timetable_status}</span>}</td>
                    <td>{f.teaches_years.map((y) => <span key={y} className={`pill ${y === year ? "pill-hi" : ""}`}>{y}</span>)}</td>
                    <td>{f.weekly_periods}</td>
                    <td>{f.previous_duties}</td>
                    <td><b>{f.current_duties}</b></td>
                    <td className="muted">{duties.map((s) => `${fmtDate(s.date).split(",")[0]} ${s.session} ${s.start}`).join(" · ")}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {view === "shortage" && (
        <div className="card">
          {result.slots.filter((s) => s.shortage).length === 0 ? <p>All slots are fully staffed.</p> :
            result.slots.filter((s) => s.shortage).map((s) => (
              <div key={s.slot_id} className="short-block">
                <h4>{fmtDate(s.date)} · {s.session} {s.name} ({s.start}–{s.end}): short by {s.shortage}</h4>
                <ul className="reasons">{s.rejected.map((r) => <li key={r.emp_code}><b>{r.name}</b>: {r.reasons.join("; ")}</li>)}</ul>
              </div>
            ))}
        </div>
      )}
    </section>
  );
}

function Stat({ label, value, tone }) {
  return <div className={`card stat ${tone || ""}`}><span>{label}</span><b>{value}</b></div>;
}
