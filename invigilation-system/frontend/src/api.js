const BASE = import.meta.env.VITE_API_BASE || "";

async function call(path, body) {
  const res = await fetch(BASE + path, body
    ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
    : undefined);
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const j = await res.json();
      if (Array.isArray(j.detail)) {
        msg = j.detail.map((d) => `${d.loc.slice(1).join(" › ")}: ${d.msg}`).join("\n");
      } else if (j.detail) msg = j.detail;
    } catch { /* keep default */ }
    throw new Error(msg);
  }
  return res.json();
}

export async function parse(timetable, faculty) {
  const fd = new FormData();
  fd.append("timetable", timetable);
  fd.append("faculty", faculty);
  const res = await fetch(BASE + "/api/parse", { method: "POST", body: fd });
  if (!res.ok) {
    let msg = `Could not read the files (${res.status})`;
    try { const j = await res.json(); if (j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* keep */ }
    throw new Error(msg);
  }
  return res.json();
}
export const allocate = (req) => call("/api/allocate", req);
export const validate = (req) => call("/api/validate", req);

export async function exportExcel(payload, templateFile) {
  const fd = new FormData();
  fd.append("payload", JSON.stringify(payload));
  if (templateFile) fd.append("template", templateFile);
  const res = await fetch(BASE + "/api/export", { method: "POST", body: fd });
  if (!res.ok) {
    let msg = `Download failed (${res.status})`;
    try {
      const j = await res.json();
      const d = j.detail;
      msg = typeof d === "string" ? d : [d.message, ...(d.problems || [])].join("\n");
    } catch { /* keep default */ }
    throw new Error(msg);
  }
  const blob = await res.blob();
  const cd = res.headers.get("Content-Disposition") || "";
  const name = (cd.match(/filename="([^"]+)"/) || [])[1] || "Invigilation Duty List.xlsx";
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
  return JSON.parse(res.headers.get("X-Export-Report") || "{}");
}
