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
