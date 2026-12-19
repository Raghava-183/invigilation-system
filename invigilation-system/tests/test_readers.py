"""Readers: faculty list + faculty-wise timetable blocks (layout of CA Even sem file)."""
import io
from pathlib import Path

import openpyxl
import pytest

from backend.excel_in import ReadError, match_names, read_faculty_list, read_timetable

TIMES = ["\n 08.15-09.00", "\n 09.00-09.45", "09.45-10.00", "\n 10.00-10.45", "\n10.45-11.30",
         "\n 11.30-12.15", "12.15-01.30", " 01.30-02.15", "\n 02.15-03.00", "\n 03.00-03.45", "\n03.45-04.30"]
NUMS = [1, 2, "BREAK", 3, 4, 5, "LUNCH BREAK", 6, 7, 8, 9]


def _block(ws, top, name, cells, merges=()):
    ws.cell(top, 2, name)
    ws.cell(top + 1, 2, "Day / Hour")
    ws.merge_cells(start_row=top + 1, start_column=2, end_row=top + 2, end_column=2)
    for i, (t, n) in enumerate(zip(TIMES, NUMS)):
        ws.cell(top + 1, 3 + i, t)
        ws.cell(top + 2, 3 + i, n)
    ws.merge_cells(start_row=top + 2, start_column=5, end_row=top + 8, end_column=5)  # BREAK column
    for d, day in enumerate(["MON", "TUE", "WED", "THU", "FRI", "SAT"]):
        ws.cell(top + 3 + d, 2, day)
    for (day_i, col), text in cells.items():
        ws.cell(top + 3 + day_i, col, text)
    for (day_i, c1, c2) in merges:
        ws.merge_cells(start_row=top + 3 + day_i, start_column=c1, end_row=top + 3 + day_i, end_column=c2)


def timetable_book():
    wb = openpyxl.Workbook()
    wb.active.title = "I BCA"
    _block(wb["I BCA"], 2, "I BCA - A", {(1, 4): "BDA"})  # class sheet: TUE 09.00 BDA
    wb.create_sheet("III BCA")
    _block(wb["III BCA"], 2, "III BCA - A", {(1, 4): "BDA"})
    wb["I BCA"].cell(6, 4).value = "ICS"   # I BCA TUE 09.00 is ICS, so BDA belongs to III BCA
    ind = wb.create_sheet("Individual")
    _block(ind, 5, "Dr. N. Veeranjaneyulu", {(0, 4): "I BCA DBS", (2, 6): "III BCA PROJECT WORK"},
           merges=[(2, 6, 8)])
    _block(ind, 15, "Mr.Irfan Sayyad(98491 91451)", {(1, 4): "BDA", (3, 10): "III BCA PROJECT WORK / I BCA OOP Lab"})
    _block(ind, 25, " MCA Soft Skills ", {})
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def faculty_book(extra_rows=()):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A5"] = "SCHOOL OF COMPUTING & INFORMATICS"
    ws["A6"] = "DEPARTMENT OF COMPUTER APPLICATIONS"
    for c, h in enumerate(["S. No", "Emp ID", "Full Name", "Designation", "Mobile Numbers"], 1):
        ws.cell(7, c, h)
    rows = [(1, 213, "Dr. N. Veeranjaneyulu", "HOD,Professor", 9347162038),
            (2, 30669, "Mr. Sayyad  Irfan", "Teaching Assistant", 9849191451),
            (3, 30667, "Ms. Tallam Sri Vyshnavi", "Teaching Assistant", "93932 93949")] + list(extra_rows)
    for r, row in enumerate(rows, 8):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_faculty_list_read():
    rows, dept, warns = read_faculty_list(faculty_book())
    assert dept == "Computer Applications" and not warns
    assert [r.emp_code for r in rows] == ["213", "30669", "30667"]
    assert rows[0].is_dr and not rows[1].is_dr
    assert rows[0].contact == "9347162038" and rows[2].contact == "93932 93949"
    assert rows[1].name == "Mr. Sayyad Irfan"


def test_faculty_list_duplicates_and_missing():
    rows, _, warns = read_faculty_list(faculty_book([(4, 213, "Dr. Copy", "", ""), (5, None, "No Code", "", "")]))
    assert len(rows) == 3
    assert any("duplicate Emp ID 213" in w for w in warns) and any("No Code" in w for w in warns)


def test_faculty_list_without_header_rejected():
    wb = openpyxl.Workbook()
    wb.active["A1"] = "hello"
    buf = io.BytesIO()
    wb.save(buf)
    with pytest.raises(ReadError):
        read_faculty_list(buf.getvalue())


def test_timetable_blocks_times_and_classes():
    tt = read_timetable(timetable_book())
    assert tt.classes == ["I BCA", "III BCA"]
    names = [b.name for b in tt.blocks]
    assert names == ["Dr. N. Veeranjaneyulu", "Mr.Irfan Sayyad", "MCA Soft Skills"]  # class sheets skipped
    dr = tt.blocks[0]
    assert ("MON", "09:00", "09:45", ["I BCA"]) in [(p.day, p.start, p.end, p.classes) for p in dr.periods]
    # merged 3-period project work on WED counts for all three periods
    wed = [(p.start, p.end) for p in dr.periods if p.day == "WED"]
    assert wed == [("10:00", "10:45"), ("10:45", "11:30"), ("11:30", "12:15")]


def test_afternoon_times_are_pm_and_break_skipped():
    tt = read_timetable(timetable_book())
    irfan = tt.blocks[1]
    assert irfan.phone == "9849191451"
    shared = [p for p in irfan.periods if p.day == "THU"][0]
    assert (shared.start, shared.end) == ("13:30", "14:15")  # "01.30-02.15" read as PM
    assert shared.classes == ["III BCA", "I BCA"] or set(shared.classes) == {"I BCA", "III BCA"}
    assert all(p.start != "09:45" for b in tt.blocks for p in b.periods)


def test_bare_subject_class_found_from_class_sheet():
    tt = read_timetable(timetable_book())
    bda = [p for p in tt.blocks[1].periods if p.text == "BDA"][0]
    assert bda.classes == ["III BCA"]
    assert any("taken as III BCA" in w for w in tt.warnings)


def test_name_matching():
    rows, _, _ = read_faculty_list(faculty_book())
    tt = read_timetable(timetable_book())
    m = match_names([r.name for r in rows], [b.name for b in tt.blocks])
    assert m[0][0] == 0 and m[1][0] == 1   # Dr. N. V. and Irfan Sayyad (reversed order) matched
    assert 2 not in m                       # Vyshnavi has no timetable


REAL_TT = Path("/home/claude/inbox3/tt.xlsx")
REAL_FAC = Path("/home/claude/inbox2/faculty.xlsx")


@pytest.mark.skipif(not (REAL_TT.exists() and REAL_FAC.exists()), reason="real files not present")
def test_real_ca_files():
    rows, dept, _ = read_faculty_list(REAL_FAC.read_bytes())
    tt = read_timetable(REAL_TT.read_bytes())
    assert len(rows) == 11 and len(tt.blocks) == 27
    assert tt.classes == ["I BCA", "II BCA", "III BCA", "I MCA", "II MCA"]
    m = match_names([r.name for r in rows], [b.name for b in tt.blocks])
    assert len(m) == 10                                       # everyone except Sri Vyshnavi
    nv = tt.blocks[m[0][0]]
    assert nv.name == "Dr. N. Veeranjaneyulu" and len(nv.periods) == 11   # sheet says 11
    assert all("kept as busy" not in w for w in tt.warnings)
