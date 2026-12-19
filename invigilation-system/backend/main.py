"""FastAPI app – shared by the web app (Vercel) and the Tauri desktop app."""
import json
import os
import re
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import ValidationError

from .demo import demo_request
from .engine import AllocationRequest, AllocationResult, ValidateRequest, allocate, validate
from .excel_in import ReadError, match_names, read_faculty_list, read_timetable
from .excel_out import ExportOptions, TemplateError, fill_template

DEFAULT_TEMPLATE = Path(__file__).parent / "excel_out" / "default_template.xlsx"
MAX_TEMPLATE_BYTES = 4 * 1024 * 1024  # Vercel request body limit is ~4.5 MB

app = FastAPI(title="Smart Invigilation Duty Allocation", version="0.1.0")

# Desktop (Tauri) and local Vite dev server call the API from another origin.
origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,tauri://localhost,http://tauri.localhost")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in origins.split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Export-Report"],
)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "version": app.version}


@app.get("/api/demo", response_model=AllocationRequest)
def demo() -> AllocationRequest:
    """Labelled demo data for trying the screens before real files arrive."""
    return demo_request()


async def _read_upload(f: UploadFile, what: str) -> bytes:
    raw = await f.read()
    if len(raw) > MAX_TEMPLATE_BYTES:
        raise HTTPException(413, f"{what} is larger than 4 MB")
    if not raw.startswith(b"PK"):
        raise HTTPException(422, f"{what} must be an .xlsx file (Excel 2007 or later)")
    return raw


@app.post("/api/parse")
async def parse_files(timetable: UploadFile = File(...), faculty: UploadFile = File(...)) -> dict:
    """Read the faculty list and the timetable workbook; match names."""
    try:
        rows, dept, fac_warn = read_faculty_list(await _read_upload(faculty, "Faculty list"))
        tt = read_timetable(await _read_upload(timetable, "Timetable"))
    except ReadError as e:
        raise HTTPException(422, str(e)) from e
    matches = match_names([r.name for r in rows], [b.name for b in tt.blocks])
    return {
        "department": dept,
        "faculty": [
            {"emp_code": r.emp_code, "name": r.name, "designation": r.designation, "contact": r.contact,
             "is_dr": r.is_dr, "exempt": r.exempt,
             "block": matches[i][0] if i in matches else None,
             "score": matches[i][1] if i in matches else 0}
            for i, r in enumerate(rows)
        ],
        "blocks": [
            {"name": b.name, "sheet": b.sheet, "phone": b.phone,
             "periods": [{"day": p.day, "start": p.start, "end": p.end, "classes": p.classes, "text": p.text}
                         for p in b.periods]}
            for b in tt.blocks
        ],
        "classes": tt.classes,
        "warnings": fac_warn + tt.warnings,
    }


@app.post("/api/allocate", response_model=AllocationResult)
def run_allocation(req: AllocationRequest) -> AllocationResult:
    return allocate(req)


@app.post("/api/validate", response_model=AllocationResult)
def run_validation(req: ValidateRequest) -> AllocationResult:
    data = req.model_dump(exclude={"assignments"})
    return validate(AllocationRequest(**data), req.assignments)


class ExportPayload(ValidateRequest):
    title: str | None = None
    program: str | None = None
    venue: str | None = None


@app.post("/api/export")
async def export_excel(payload: str = Form(...), template: UploadFile | None = File(None)) -> Response:
    """Fill the prescribed duty-list template. Refuses if any duty clashes."""
    try:
        data = ExportPayload.model_validate(json.loads(payload))
    except (json.JSONDecodeError, ValidationError) as e:
        raise HTTPException(422, f"Invalid export data: {e}") from e

    req = AllocationRequest(**data.model_dump(exclude={"assignments", "title", "program", "venue"}))
    check = validate(req, data.assignments)
    if not check.valid:
        problems = [f"{i.emp_code} in {i.slot_id}: {'; '.join(i.errors)}" for i in check.issues if i.errors]
        raise HTTPException(409, {"message": "Fix these clashes before downloading", "problems": problems})

    if template is not None:
        raw = await template.read()
        if len(raw) > MAX_TEMPLATE_BYTES:
            raise HTTPException(413, "Template file is larger than 4 MB")
        if not raw.startswith(b"PK"):
            raise HTTPException(422, "Template must be an .xlsx file")
    else:
        raw = DEFAULT_TEMPLATE.read_bytes()

    try:
        out, report = fill_template(raw, req, data.assignments,
                                    ExportOptions(title=data.title, program=data.program, venue=data.venue))
    except TemplateError as e:
        raise HTTPException(422, str(e)) from e
    if not report.ok:
        raise HTTPException(500, {"message": "Generated file failed its checks", "problems": report.checks})

    name = re.sub(r"[^A-Za-z0-9 ._-]+", "", data.exams[0].name if data.exams else "Duty list").strip() or "Duty list"
    summary = {"checks": report.checks, "warnings": report.warnings, "shortage": check.total_shortage}
    return Response(
        content=out,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{name} - Invigilation Duty List.xlsx"',
            "X-Export-Report": json.dumps(summary, ensure_ascii=True),
        },
    )
