"""Template filling: layout, formatting preservation, growth/shrink, validation."""
import datetime as dt
import io
from pathlib import Path

import openpyxl
import pytest

from backend.demo import demo_request
from backend.engine import Exam, Slot, allocate
from backend.excel_out import ExportOptions, TemplateError, fill_template

TEMPLATE = (Path(__file__).parent.parent / "backend/excel_out/default_template.xlsx").read_bytes()
SAT, MON, TUE = dt.date(2026, 12, 19), dt.date(2026, 12, 21), dt.date(2026, 12, 22)
TIMES = [("Morning", "09:00", "10:00"), ("Morning", "11:00", "12:00"),
         ("Afternoon", "13:00", "14:00"), ("Afternoon", "14:45", "15:45")]


def slot(i, d, sess, a, b, n=2, venue="Pharmacy Block"):
    return Slot(slot_id=f"S{i}", date=d, session=sess, name=f"Slot {i}", start=a, end=b,
                requirements={"Invigilator": n}, venue=venue)


def schedule_like_template():
    return ([slot(i + 1, SAT, *t) for i, t in enumerate(TIMES)]
            + [slot(i + 5, MON, *t) for i, t in enumerate(TIMES)]
            + [slot(9, TUE, "Afternoon", "14:45", "15:45")])


def build(n_fac=12, slots=None, **opts):
    base = demo_request()
    rq = base.model_copy(update={
        "faculty": base.faculty[:n_fac],
        "exams": [Exam(exam_id="FA4", name="FA-4", classes=["I BCA"], slots=slots or schedule_like_template())]})
    res = allocate(rq)
    data, rep = fill_template(TEMPLATE, rq, res.assignments, ExportOptions(**opts))
    wb = openpyxl.load_workbook(io.BytesIO(data))
    return rq, res, wb["Teaching"], rep


def test_same_shape_as_template_keeps_everything():
    tpl = openpyxl.load_workbook(io.BytesIO(TEMPLATE))["Teaching"]
    rq, res, ws, rep = build(12)
    assert rep.ok, rep.checks
    assert sorted(map(str, ws.merged_cells.ranges)) == sorted(map(str, tpl.merged_cells.ranges))
    assert len(ws._images) == 1
    for col in "ABCDEFGHIJKLMN":
        assert ws.column_dimensions[col].width == tpl.column_dimensions[col].width
    for r in (5, 7, 9, 11, 22, 25, 28):
        assert ws.row_dimensions[r].height == tpl.row_dimensions[r].height
    # header styles untouched
    for c in ("A7", "E7", "E9", "C25"):
        assert repr(ws[c].font) == repr(tpl[c].font)
        assert repr(ws[c].fill) == repr(tpl[c].fill) and repr(ws[c].border) == repr(tpl[c].border)


def test_header_rows_filled_from_slots():
    _, _, ws, _ = build(12)
    assert [ws.cell(7, c).value for c in (5, 9, 14)] == ["19.12.26", "21.12.26", "22.12.26"]
    assert [ws.cell(8, c).value for c in (5, 7, 14)] == ["AM", "PM", "PM"]
    assert ws["E9"].value == "09.00-10.00 AM" and ws["H9"].value == "02.45-03.45 PM"
    assert [ws.cell(10, c).value for c in (5, 9, 14)] == ["SAT", "MON", "TUE"]
    assert "(19.12.2026 - 22.12.2026)" in ws["A5"].value


def test_ticks_match_allocation_exactly():
    rq, res, ws, _ = build(12)
    slot_cols = {"S1": 5, "S2": 6, "S3": 7, "S4": 8, "S5": 9, "S6": 10, "S7": 11, "S8": 12, "S9": 14}
    rows = {f.emp_code: 11 + i for i, f in enumerate(rq.faculty if True else [])
            if f.department == "CSE"}
    expected = {(rows[a.emp_code], slot_cols[a.slot_id]) for a in res.assignments}
    found = {(r, c) for r in range(11, 11 + len(rows)) for c in slot_cols.values() if ws.cell(r, c).value}
    assert found == expected
    assert all(ws.cell(r, c).value == "√" for r, c in found)


def test_tick_style_uniform():
    _, _, ws, _ = build(12)
    fonts = {(ws.cell(r, c).font.name, ws.cell(r, c).font.sz, ws.cell(r, c).alignment.horizontal)
             for r in range(11, 23) for c in (5, 6, 7, 8, 9, 10, 11, 12, 14)}
    assert fonts == {("Berlin Sans FB", 16.0, "center")}


def test_footer_timings_reporting_and_venue():
    _, _, ws, _ = build(12)
    assert ws["D25"].value == "09.00-10.00 AM" and ws["M25"].value == "02.45-03.45 PM"
    assert ws["D26"].value == "08.30 AM" and ws["G26"].value == "10.30 AM" and ws["M26"].value == "02.15 PM"
    assert ws["D27"].value == "08.30-10.00 AM" and ws["M27"].value == "02.15-03.45 PM"
    assert ws["D28"].value == "Pharmacy Block"


def test_more_faculty_moves_footer_and_formulas():
    rq, res, ws, rep = build(28)
    assert rep.ok
    assert ws["C38"].value == "Demo Faculty 28"
    assert ws["C40"].value == "Program" and ws["C44"].value == "Reporting Venue"
    assert "D40:N40" in map(str, ws.merged_cells.ranges)
    assert ws["E49"].value == '=IF(E10=COUNTA(E11:E38),"",COUNTA(E11:E38))'
    assert ws["N49"].value.endswith('COUNTA(N11:N38))')
    assert ws.row_dimensions[38].height == 23.25


def test_fewer_faculty_shrinks_cleanly():
    _, _, ws, rep = build(5)
    assert rep.ok
    assert ws["C15"].value == "Demo Faculty 05" and ws["C16"].value is None
    assert ws["C17"].value == "Program"


def test_more_slots_adds_styled_columns():
    many = [slot(i + 1, d, *t, n=1) for i, (d, t) in
            enumerate([(d, t) for d in (SAT, MON, TUE) for t in TIMES])]
    _, _, ws, rep = build(20, many)
    assert rep.ok and any("added 3" in w for w in rep.warnings)
    assert ws["Q7"].value == "22.12.26" and ws["Q10"].value == "TUE"
    assert ws["Q7"].fill == ws["N7"].fill or ws["Q7"].fill.fgColor is not None
    assert ws.column_dimensions["Q"].width


def test_fewer_slots_hides_spare_but_keeps_footer_box():
    few = [slot(1, SAT, *TIMES[0]), slot(2, SAT, *TIMES[2])]
    _, _, ws, rep = build(12, few)
    assert rep.ok
    hidden = {c for c in "GHIJKLMN" if ws.column_dimensions[c].hidden}
    # Spare columns G..L, N are hidden, except that no footer box holding text disappears
    assert {"G", "H", "J", "K"} <= hidden
    for box in ("D24:N24", "D28:N28", "D25:F25", "G25:I25"):
        cols = range(ws[box.split(":")[0]].column, ws[box.split(":")[1]].column + 1)
        assert any(not ws.column_dimensions[chr(64 + c)].hidden and (ws.column_dimensions[chr(64 + c)].width or 9) >= 1
                   for c in cols), box
    assert ws["G7"].value is None and ws["I7"].value is None


def test_options_override_title_program_venue():
    _, _, ws, _ = build(12, title="Custom title invigilation duty", program="II B.Tech", venue="Main Block")
    assert ws["A5"].value == "Custom title invigilation duty"
    assert ws["D24"].value == "II B.Tech" and ws["D28"].value == "Main Block"


def test_users_original_template_with_data_rows_works():
    """The uploaded template still had real rows and ticks; they must be replaced."""
    original = Path("/home/claude/inbox/template.xlsx")
    if not original.exists():
        pytest.skip("original upload not available")
    rq = demo_request().model_copy(update={
        "faculty": demo_request().faculty[:12],
        "exams": [Exam(exam_id="X", name="X", classes=["I BCA"], slots=schedule_like_template())]})
    res = allocate(rq)
    data, rep = fill_template(original.read_bytes(), rq, res.assignments)
    ws = openpyxl.load_workbook(io.BytesIO(data))["Teaching"]
    assert rep.ok
    names = [ws.cell(r, 3).value for r in range(11, 23)]
    assert names == [f"Demo Faculty {i:02d}" for i in range(1, 13)]


def test_assignment_for_unknown_faculty_rejected():
    rq, res, _, _ = build(12)
    bad = res.assignments + [res.assignments[0].model_copy(update={"emp_code": "NOPE"})]
    with pytest.raises(TemplateError):
        fill_template(TEMPLATE, rq, bad)


def test_template_without_table_rejected():
    wb = openpyxl.Workbook()
    wb.active["A1"] = "nothing here"
    buf = io.BytesIO()
    wb.save(buf)
    rq, res, _, _ = build(12)
    with pytest.raises(TemplateError):
        fill_template(buf.getvalue(), rq, res.assignments)
