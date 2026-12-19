import React, { useMemo, useState } from "react";
import * as api from "./api.js";

let uid = 0;
const nid = (p) => `${p}${++uid}`;
const DAY = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"];
const fmtDate = (d) =>
  new Date(d + "T00:00:00").toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", year: "numeric" });

// Your usual day: 2 morning + 2 afternoon slots (times from the CA duty list).
function defaultSessions(n = 2) {
  return [
    { id: nid("se"), name: "Morning", slots: [
      { id: nid("sl"), name: "Slot 1", start: "09:00", end: "10:00", required: n },
      { id: nid("sl"), name: "Slot 2", start: "11:00", end: "12:00", required: n } ] },
    { id: nid("se"), name: "Afternoon", slots: [
      { id: nid("sl"), name: "Slot 3", start: "13:00", end: "14:00", required: n },
      { id: nid("sl"), name: "Slot 4", start: "14:45", end: "15:45", required: n } ] },
  ];
}
function nextDay(d) {
  if (!d) return "";
  const x = new Date(d + "T00:00:00");
  x.setDate(x.getDate() + 1);
  if (x.getDay() === 0) x.setDate(x.getDate() + 1); // skip Sunday
  return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
}

export default function App() {
  const [tab, setTab] = useState("upload");
  const [files, setFiles] = useState({ timetable: null, faculty: null, template: null });
  const [parsed, setParsed] = useState(null);
  const [rows, setRows] = useState([]);
  const [drLimit, setDrLimit] = useState(2);
  const [exam, setExam] = useState({ name: "", classes: [], venue: "", dates: [] });
  const [result, setResult] = useState(null);
  const [assignments, setAssignments] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [seed, setSeed] = useState(1);

  async function readFiles() {
    setBusy(true); setError("");
    try {
      const p = await api.parse(files.timetable, files.faculty);
      setParsed(p);
      setRows(p.faculty.map((f) => ({ ...f, include: !f.exempt, limit: f.is_dr ? drLimit : "", noClasses: false })));
      setResult(null);
      setTab("faculty");
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }

  function buildRequest() {
    const dept = parsed.department;
    const faculty = rows.map((f) => ({
      emp_code: f.emp_code, name: f.name, department: dept, designation: f.designation, contact: f.contact,
      exempt: !f.include,
      fixed_duties: f.limit === "" || f.limit === null ? null : Number(f.limit),
      timetable_verified: f.block !== null ? true : (f.noClasses ? true : null),
    }));
    const timetable = [];
    for (const f of rows) {
      if (f.block === null) continue;
      for (const p of parsed.blocks[f.block].periods) {
        for (const c of (p.classes.length ? p.classes : [""])) {
          timetable.push({ emp_code: f.emp_code, day: p.day, start: p.start, end: p.end, class_name: c, subject: p.text });
        }
      }
    }
    const slots = [];
    for (const d of exam.dates)
      for (const se of d.sessions)
        for (const sl of se.slots)
          slots.push({ slot_id: sl.id, date: d.date, session: se.name, name: sl.name, start: sl.start, end: sl.end,
            requirements: { Invigilator: Number(sl.required) || 0 }, venue: exam.venue });
    return { department: dept, faculty, timetable, seed,
      exams: [{ exam_id: "EXAM", name: exam.name || "Examination", classes: exam.classes, department: dept, slots }] };
  }

  function examProblem() {
    if (!exam.classes.length) return "Tick at least one class that is writing the exam.";
    if (!exam.dates.length) return "Add at least one exam date.";
    if (exam.dates.some((d) => !d.date)) return "Every exam date needs a date.";
    if (new Set(exam.dates.map((d) => d.date)).size !== exam.dates.length) return "The same date is added twice.";
    for (const d of exam.dates) for (const se of d.sessions) for (const sl of se.slots)
      if (!sl.start || !sl.end || sl.start >= sl.end) return `${fmtDate(d.date)} ${se.name} ${sl.name}: start must be before end.`;
    return "";
  }

  async function generate(keepLocked) {
    const prob = examProblem();
    if (prob) { setError(prob); return; }
    setBusy(true); setError("");
    try {
      const locked = keepLocked ? assignments.filter((a) => a.locked) : [];
      const r = await api.allocate({ ...buildRequest(), locked });
      setResult(r); setAssignments(r.assignments); setTab("result");
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }

  async function revalidate(next) {
    setAssignments(next); setBusy(true); setError("");
    try { setResult(await api.validate({ ...buildRequest(), assignments: next })); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  }

  async function download(opts) {
    setBusy(true); setError("");
    try {
      return await api.exportExcel({ ...buildRequest(), assignments, title: opts.title || null,
        program: opts.program || null, venue: exam.venue || null }, files.template);
    } catch (e) { setError(e.message); return null; } finally { setBusy(false); }
  }

  const steps = [["upload", "1 · Upload"], ["faculty", "2 · Faculty"], ["exam", "3 · Exam"], ["result", "4 · Duties"]];
  const enabled = { upload: true, faculty: !!parsed, exam: !!parsed, result: !!result };

  return (
    <div className="app">
      <header className="top">
        <div className="brand">
          <div className="logo">SI</div>
          <div>
            <h1>Invigilation Duty Allocation</h1>
            <span className="sub">{parsed ? `Department of ${parsed.department}` : "Upload the timetable and faculty list to start"}</span>
          </div>
        </div>
      </header>

      <nav className="tabs">
        {steps.map(([k, l]) => (
          <button key={k} className={tab === k ? "on" : ""} disabled={!enabled[k]} onClick={() => setTab(k)}>{l}</button>
        ))}
      </nav>

      {error && <pre className="error">{error}</pre>}

      <main>
        {tab === "upload" && <Upload files={files} setFiles={setFiles} onRead={readFiles} busy={busy} parsed={parsed} />}
        {tab === "faculty" && parsed && <FacultyCheck parsed={parsed} rows={rows} setRows={setRows}
          drLimit={drLimit} setDrLimit={setDrLimit} onNext={() => setTab("exam")} />}
        {tab === "exam" && parsed && <ExamSetup exam={exam} setExam={setExam} classes={parsed.classes}
          seed={seed} setSeed={setSeed} onRun={() => generate(false)} busy={busy} />}
        {tab === "result" && result && <ResultView result={result} rows={rows} assignments={assignments}
          onChange={revalidate} onRegenerate={() => generate(true)} onDownload={download} busy={busy}
          defaultProgram={exam.classes.join(" & ")} hasTemplate={!!files.template} />}
      </main>
    </div>
  );
}

/* ---------------- 1. Upload ---------------- */

function FilePick({ label, hint, file, onPick, required }) {
  return (
    <label className={`drop ${file ? "has" : ""}`}>
      <b>{label}{required && " *"}</b>
      <span className="muted">{file ? file.name : hint}</span>
      <input type="file" accept=".xlsx" onChange={(e) => onPick(e.target.files[0] || null)} />
    </label>
  );
}

function Upload({ files, setFiles, onRead, busy, parsed }) {
  const set = (k) => (f) => setFiles((s) => ({ ...s, [k]: f }));
  return (
    <section>
      <div className="drops">
        <FilePick label="Timetable" required file={files.timetable} onPick={set("timetable")}
          hint="Workbook with the faculty-wise sheet (e.g. CA Even sem Time Tables.xlsx)" />
        <FilePick label="Faculty list" required file={files.faculty} onPick={set("faculty")}
          hint="Emp ID, Full Name, Designation, Mobile" />
        <FilePick label="Duty list template" file={files.template} onPick={set("template")}
          hint="Optional – the built-in CA invigilation duty list is used if empty" />
      </div>
      <div className="row between">
        <span className="muted">Files are read only for this session; nothing is stored.</span>
        <button className="primary" disabled={busy || !files.timetable || !files.faculty} onClick={onRead}>
          {busy ? "Reading…" : "Read files →"}</button>
      </div>
      {parsed && <p className="hint">Last read: {parsed.faculty.length} faculty, {parsed.blocks.length} timetable blocks,
        classes {parsed.classes.join(", ")}.</p>}
    </section>
  );
}

/* ---------------- 2. Faculty ---------------- */

function FacultyCheck({ parsed, rows, setRows, drLimit, setDrLimit, onNext }) {
  const upd = (i, patch) => setRows((rs) => rs.map((r, k) => (k === i ? { ...r, ...patch } : r)));
  const used = new Set(rows.map((r) => r.block).filter((b) => b !== null));
  const unmatched = parsed.blocks.map((b, i) => ({ ...b, i })).filter((b) => !used.has(b.i));
  const matched = rows.filter((r) => r.block !== null).length;
  const [showWarn, setShowWarn] = useState(false);

  return (
    <section>
      <div className="cards">
        <Stat label="Faculty in list" value={rows.length} />
        <Stat label="Timetable matched" value={`${matched} / ${rows.length}`} tone={matched === rows.length ? "good" : ""} />
        <Stat label="Taking duties" value={rows.filter((r) => r.include).length} />
        <div className="card stat">
          <span>Duties for each Dr.</span>
          <input type="number" min="0" className="big-input" value={drLimit} onChange={(e) => {
            const v = e.target.value; setDrLimit(v);
            setRows((rs) => rs.map((r) => (r.is_dr ? { ...r, limit: v } : r)));
          }} />
        </div>
      </div>
      <p className="hint">
        Dr. faculty get the number above (given first, never more). Leave a limit empty for “as required”.
        Untick anyone who should not get duties (e.g. on leave). Check that each person is linked to the right
        timetable – names are spelled differently in the two files.
      </p>
      <div className="card">
        <table className="data">
          <thead><tr><th>Duties</th><th>Emp ID</th><th>Name</th><th>Designation</th><th>Mobile</th><th>Timetable</th><th>Max duties</th></tr></thead>
          <tbody>
            {rows.map((r, i) => {
              const b = r.block !== null ? parsed.blocks[r.block] : null;
              return (
                <tr key={r.emp_code} className={r.include ? "" : "dim"}>
                  <td><input type="checkbox" checked={r.include} onChange={(e) => upd(i, { include: e.target.checked })} /></td>
                  <td className="mono">{r.emp_code}</td>
                  <td>{r.name}{r.is_dr && <span className="pill pill-hi">Dr.</span>}</td>
                  <td className="muted">{r.designation}</td>
                  <td className="mono">{r.contact}</td>
                  <td>
                    <select value={r.block ?? ""} onChange={(e) => upd(i, { block: e.target.value === "" ? null : Number(e.target.value) })}>
                      <option value="">— no timetable —</option>
                      {parsed.blocks.map((bl, k) => (!used.has(k) || k === r.block) &&
                        <option key={k} value={k}>{bl.name} ({bl.periods.length} periods)</option>)}
                    </select>
                    {b && <div className="tiny">{[...new Set(b.periods.flatMap((p) => p.classes))].join(", ") || "no classes"}</div>}
                    {!b && <label className="tiny inline-check"><input type="checkbox" checked={r.noClasses}
                      onChange={(e) => upd(i, { noClasses: e.target.checked })} /> Has no classes (always free)</label>}
                    {!b && !r.noClasses && <div className="tiny warn">Not given duties until linked or marked free</div>}
                  </td>
                  <td><input type="number" min="0" className="small" placeholder="as req." value={r.limit ?? ""}
                    onChange={(e) => upd(i, { limit: e.target.value })} /></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {unmatched.length > 0 && <p className="hint">Timetable blocks not in the faculty list (not given duties): {unmatched.map((b) => b.name).join(", ")}.</p>}
      {parsed.warnings.length > 0 && (
        <div className="card">
          <button className="linklike" onClick={() => setShowWarn(!showWarn)}>{showWarn ? "▾" : "▸"} {parsed.warnings.length} timetable notes</button>
          {showWarn && <ul className="reasons">{parsed.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>}
        </div>
      )}
      <div className="row end"><button className="primary" onClick={onNext}>Next: exam details →</button></div>
    </section>
  );
}

/* ---------------- 3. Exam ---------------- */

function ExamSetup({ exam, setExam, classes, seed, setSeed, onRun, busy }) {
  const upd = (fn) => setExam((s) => { const c = structuredClone(s); fn(c); return c; });
  const total = exam.dates.reduce((a, d) => a + d.sessions.reduce((b, se) =>
    b + se.slots.reduce((c, sl) => c + (Number(sl.required) || 0), 0), 0), 0);
  const toggleClass = (c) => upd((s) => { s.classes = s.classes.includes(c) ? s.classes.filter((x) => x !== c) : [...s.classes, c]; });

  return (
    <section>
      <div className="card grid3">
        <label>Examination name<input placeholder="e.g. I BCA FA-4" value={exam.name} onChange={(e) => upd((s) => (s.name = e.target.value))} /></label>
        <label>Reporting venue<input placeholder="e.g. Pharmacy Block" value={exam.venue} onChange={(e) => upd((s) => (s.venue = e.target.value))} /></label>
        <div className="stat-inline"><b>{total}</b><span>invigilators needed in total</span></div>
      </div>

      <div className="card">
        <b>Which classes are writing?</b>
        <div className="chips">
          {classes.map((c) => (
            <button key={c} className={`chip ${exam.classes.includes(c) ? "on" : ""}`} onClick={() => toggleClass(c)}>{c}</button>
          ))}
        </div>
        <p className="hint" style={{ margin: "8px 0 0" }}>
          Periods of these classes are treated as cancelled during the exam, so their teachers are free. Every other
          period still runs, with a 30-minute gap needed around it. Each person gets at most one morning and one afternoon duty a day.
        </p>
      </div>

      {exam.dates.map((d, di) => (
        <div className="card date-card" key={d.id}>
          <div className="row between">
            <div className="row">
              <label className="inline">Date
                <input type="date" value={d.date} onChange={(e) => upd((s) => (s.dates[di].date = e.target.value))} />
              </label>
              <span className="muted">{d.date && `${DAY[new Date(d.date + "T00:00:00").getDay()]}`}</span>
            </div>
            <div className="row">
              <button className="ghost" onClick={() => upd((s) => s.dates[di].sessions.push({ id: nid("se"), name: "Session", slots: [] }))}>+ Session</button>
              <button className="ghost danger" onClick={() => upd((s) => s.dates.splice(di, 1))}>Remove date</button>
            </div>
          </div>
          {d.sessions.map((se, si) => (
            <div className="session" key={se.id}>
              <div className="row between">
                <input className="session-name" value={se.name} onChange={(e) => upd((s) => (s.dates[di].sessions[si].name = e.target.value))} />
                <div className="row">
                  <button className="ghost" onClick={() => upd((s) => s.dates[di].sessions[si].slots.push(
                    { id: nid("sl"), name: `Slot ${se.slots.length + 1}`, start: "09:00", end: "10:00", required: 2 }))}>+ Slot</button>
                  <button className="ghost danger" onClick={() => upd((s) => s.dates[di].sessions.splice(si, 1))}>Remove</button>
                </div>
              </div>
              <table className="slots">
                <thead><tr><th>Slot</th><th>Start</th><th>End</th><th>Invigilators</th><th /></tr></thead>
                <tbody>
                  {se.slots.map((sl, li) => {
                    const set = (k) => (e) => upd((s) => (s.dates[di].sessions[si].slots[li][k] = e.target.value));
                    return (
                      <tr key={sl.id}>
                        <td><input value={sl.name} onChange={set("name")} /></td>
                        <td><input type="time" value={sl.start} onChange={set("start")} /></td>
                        <td><input type="time" value={sl.end} onChange={set("end")} /></td>
                        <td><input type="number" min="0" value={sl.required} onChange={set("required")} /></td>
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
        <div className="row">
          <button className="ghost" onClick={() => upd((s) => s.dates.push({ id: nid("d"), date: nextDay(s.dates.at(-1)?.date), sessions: defaultSessions() }))}>+ Add exam date</button>
          {exam.dates.length > 0 && <button className="ghost" onClick={() => upd((s) => {
            const last = s.dates.at(-1);
            const copy = structuredClone(last);
            copy.id = nid("d"); copy.date = nextDay(last.date);
            copy.sessions.forEach((se) => { se.id = nid("se"); se.slots.forEach((sl) => (sl.id = nid("sl"))); });
            s.dates.push(copy);
          })}>⧉ Copy previous date</button>}
        </div>
        <div className="row">
          <label className="inline muted" title="Change to get a different fair arrangement">Shuffle
            <input type="number" className="small" value={seed} onChange={(e) => setSeed(Number(e.target.value))} /></label>
          <button className="primary" disabled={busy} onClick={onRun}>{busy ? "Generating…" : "Generate duties →"}</button>
        </div>
      </div>
    </section>
  );
}

/* ---------------- 4. Duties ---------------- */

function ResultView({ result, rows, assignments, onChange, onRegenerate, onDownload, busy, defaultProgram, hasTemplate }) {
  const [view, setView] = useState("slot");
  const [exp, setExp] = useState({ title: "", program: defaultProgram });
  const [expReport, setExpReport] = useState(null);
  const names = useMemo(() => Object.fromEntries(rows.map((f) => [f.emp_code, f.name])), [rows]);
  const stat = useMemo(() => Object.fromEntries(result.faculty.map((f) => [f.emp_code, f])), [result.faculty]);
  const issueMap = useMemo(() => {
    const m = {};
    for (const i of result.issues) m[`${i.slot_id}|${i.emp_code}`] = i;
    return m;
  }, [result.issues]);
  const examClasses = result.slots[0]?.classes || [];
  const teachesExam = (code) => (stat[code]?.teaches_classes || []).some((c) => examClasses.includes(c));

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
          <span className="muted">{hasTemplate ? "Fills the template you uploaded." : "Fills the CA invigilation duty list template."} Blocked while any duty clashes.</span>
        </div>
        <div className="row export-row">
          <label>Title (optional)<input placeholder="Keep the template title, update dates" value={exp.title}
            onChange={(e) => setExp({ ...exp, title: e.target.value })} /></label>
          <label>Program (footer)<input value={exp.program} onChange={(e) => setExp({ ...exp, program: e.target.value })} /></label>
          <button className="primary" disabled={busy || errors > 0} onClick={async () => setExpReport(await onDownload(exp))}>⬇ Download Excel</button>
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
                    <div><b>{s.session} · {s.name || s.slot_id}</b><div className="muted">{s.start}–{s.end}</div></div>
                    <span className={`count ${s.shortage ? "bad" : "good"}`}>{mine.length}/{req}</span>
                  </div>
                  <ul className="people">
                    {mine.map((a) => {
                      const iss = issueMap[`${a.slot_id}|${a.emp_code}`];
                      return (
                        <li key={a.emp_code} className={iss?.errors.length ? "has-err" : ""}>
                          <span>{names[a.emp_code]}
                            {teachesExam(a.emp_code) && <span className="pill pill-hi" title="Teaches a writing class">exam class</span>}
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
                    <option value="">+ Add free faculty ({s.alternates.length})</option>
                    {s.alternates.map((c) => <option key={c} value={c}>{names[c]} — {stat[c]?.current_duties ?? 0} duties</option>)}
                  </select>
                  {s.rejected.length > 0 && (
                    <details><summary>{s.rejected.length} not available, and why</summary>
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
            <thead><tr><th>Name</th><th>Teaches</th><th>Periods/week</th><th>Limit</th><th>Duties</th><th>When</th></tr></thead>
            <tbody>
              {[...result.faculty].sort((a, b) => b.current_duties - a.current_duties || a.name.localeCompare(b.name)).map((f) => {
                const duties = assignments.filter((a) => a.emp_code === f.emp_code)
                  .map((a) => result.slots.find((s) => s.slot_id === a.slot_id)).filter(Boolean)
                  .sort((x, y) => (x.date + x.start).localeCompare(y.date + y.start));
                return (
                  <tr key={f.emp_code} className={f.exempt ? "dim" : ""}>
                    <td>{f.name}{f.exempt && <span className="pill">no duties</span>}{f.timetable_status !== "ok" && <span className="pill warn-pill">no timetable</span>}</td>
                    <td>{f.teaches_classes.map((c) => <span key={c} className={`pill ${examClasses.includes(c) ? "pill-hi" : ""}`}>{c}</span>)}</td>
                    <td>{f.weekly_periods}</td>
                    <td>{f.fixed_duties ?? "as req."}</td>
                    <td><b>{f.current_duties}</b></td>
                    <td className="muted">{duties.map((s) => `${fmtDate(s.date).split(",")[0]} ${s.start}`).join(" · ")}</td>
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
