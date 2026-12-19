from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from backend.db import Base
from backend import tables  # noqa: F401  (registers tables)
from api.index import app

client = TestClient(app)


def test_health():
    assert client.get("/api/health").json()["status"] == "ok"


def test_demo_allocation_round_trip():
    demo = client.get("/api/demo").json()
    res = client.post("/api/allocate", json=demo)
    assert res.status_code == 200
    body = res.json()
    assert body["valid"] is True
    assert body["total_required"] == 48
    codes = {a["emp_code"] for a in body["assignments"]}
    assert "ECE001" not in codes and "DEMO027" not in codes and "DEMO026" not in codes

    check = client.post("/api/validate", json={**demo, "assignments": body["assignments"]})
    assert check.json()["valid"] is True and check.json()["issues"] == []


def test_bad_time_gives_clear_error():
    demo = client.get("/api/demo").json()
    demo["exams"][0]["slots"][0]["start"] = "25:00"
    res = client.post("/api/allocate", json=demo)
    assert res.status_code == 422
    assert "Invalid time" in res.text


def test_tables_create_on_sqlite():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    names = set(inspect(eng).get_table_names())
    assert {"faculty", "faculty_timetables", "exam_slots", "duty_allocations", "audit_logs"} <= names


def _export_payload():
    demo = client.get("/api/demo").json()
    res = client.post("/api/allocate", json=demo).json()
    return demo, res


def test_export_returns_filled_template():
    import io, json
    import openpyxl
    demo, res = _export_payload()
    payload = {**demo, "assignments": res["assignments"], "program": "I - B.Tech"}
    r = client.post("/api/export", data={"payload": json.dumps(payload)})
    assert r.status_code == 200, r.text
    assert "Invigilation Duty List.xlsx" in r.headers["content-disposition"]
    report = json.loads(r.headers["x-export-report"])
    assert report["shortage"] == res["total_shortage"]
    ws = openpyxl.load_workbook(io.BytesIO(r.content))["Teaching"]
    assert ws["C11"].value == "Demo Faculty 01"


def test_export_with_uploaded_template():
    import json
    from pathlib import Path
    demo, res = _export_payload()
    tpl = (Path(__file__).parent.parent / "backend/excel_out/default_template.xlsx").read_bytes()
    r = client.post("/api/export", data={"payload": json.dumps({**demo, "assignments": res["assignments"]})},
                    files={"template": ("t.xlsx", tpl)})
    assert r.status_code == 200


def test_export_blocked_on_clash():
    import json
    demo, res = _export_payload()
    a = res["assignments"]
    dup = {**a[0], "slot_id": a[1]["slot_id"], "source": "manual"} if a[0]["slot_id"] != a[1]["slot_id"] else None
    clash = a + [{**a[0], "source": "manual"}]  # same person twice in the same slot
    r = client.post("/api/export", data={"payload": json.dumps({**demo, "assignments": clash})})
    assert r.status_code == 409
    assert "clashes" in r.text


def test_export_rejects_non_excel_template():
    import json
    demo, res = _export_payload()
    r = client.post("/api/export", data={"payload": json.dumps({**demo, "assignments": res["assignments"]})},
                    files={"template": ("t.xlsx", b"not excel")})
    assert r.status_code == 422
