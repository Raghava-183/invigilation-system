"""Fill the prescribed "Invigilation duty list" Excel template.

The layout is detected from the template itself, not hard-coded:

    rows 7-10   header block: date / AM-PM / time / day, one column per slot
    rows 11..   one row per faculty: SL. No, EmpID, Name, Mobile, then a
                tick (√) under every slot the person invigilates
    footer      Program, Assessment Timings, Staff Reporting Time,
                Invigilation Duty Time, Reporting Venue, and a count row

Everything else (logo, title, fonts, fills, borders, column colours, row
heights, merged cells, sheet names and order) is kept. When there are more
faculty or slots than the template has rows/columns, new rows/columns copy
the template's own styles; spare slot columns are hidden, not deleted.
"""
from __future__ import annotations

import datetime as dt
import io
import re
from copy import copy
from dataclasses import dataclass, field

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from ..engine.models import Assignment, AllocationRequest, Slot, to_minutes

TICK = "√"
DAY_NAMES = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
ROLE_MARKS = {"invigilator": TICK, "chief superintendent": "CS",
              "additional chief superintendent": "ACS", "squad": "SQ", "reliever": "R"}


class TemplateError(ValueError):
    pass


@dataclass
class ExportOptions:
    title: str | None = None          # replaces the title line; default = keep, update date range
    program: str | None = None        # "Program" footer value
    venue: str | None = None          # "Reporting Venue" footer value
    sheet: str | None = None          # default: the sheet that holds the duty table
    reporting_minutes_before: int = 30


@dataclass
class ExportReport:
    ok: bool
    checks: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- helpers

def _text(v) -> str:
    return "" if v is None else str(v).strip()


def _clock(minutes: int) -> tuple[str, str]:
    """570 -> ('09.30', 'AM')"""
    h, m = divmod(minutes, 60)
    ampm = "AM" if h < 12 else "PM"
    h12 = h % 12 or 12
    return f"{h12:02d}.{m:02d}", ampm


def time_range(start: str, end: str) -> str:
    a, _ = _clock(to_minutes(start))
    b, ampm = _clock(to_minutes(end))
    return f"{a}-{b} {ampm}"


def _session_mark(slot: Slot) -> str:
    s = slot.session.strip().lower()
    if s.startswith(("morn", "fn", "forenoon", "am")):
        return "AM"
    if s.startswith(("after", "even", "an", "pm")):
        return "PM"
    return "AM" if to_minutes(slot.start) < 12 * 60 else "PM"


def _copy_style(src, dst) -> None:
    if src.has_style:
        dst.font = copy(src.font)
        dst.fill = copy(src.fill)
        dst.border = copy(src.border)
        dst.alignment = copy(src.alignment)
        dst.number_format = src.number_format
        dst.protection = copy(src.protection)


def _as_number_if_digits(value: str):
    v = _text(value)
    return int(v) if v.isdigit() and len(v) <= 15 else v


# ---------------------------------------------------------------- layout

@dataclass
class _Layout:
    ws: Worksheet
    header_top: int
    header_bottom: int
    row_date: int
    row_session: int
    row_time: int
    row_day: int
    col_sl: int
    col_emp: int
    col_name: int
    col_mobile: int | None
    slot_cols: list[int]
    data_start: int
    data_end: int
    footer_start: int | None
    max_row: int


def _find_table_sheet(wb, wanted: str | None) -> Worksheet:
    if wanted:
        if wanted not in wb.sheetnames:
            raise TemplateError(f"Sheet '{wanted}' not found. Sheets: {', '.join(wb.sheetnames)}")
        return wb[wanted]
    for ws in wb.worksheets:
        for row in ws.iter_rows(max_row=min(ws.max_row, 40)):
            for c in row:
                if re.fullmatch(r"sl\.?\s*no\.?", _text(c.value).lower()):
                    return ws
    raise TemplateError("Could not find a sheet with a 'SL. No.' header column")


def _detect(ws: Worksheet) -> _Layout:
    sl = None
    for row in ws.iter_rows(max_row=min(ws.max_row, 40)):
        for c in row:
            if re.fullmatch(r"sl\.?\s*no\.?", _text(c.value).lower()):
                sl = c
                break
        if sl:
            break
    if sl is None:
        raise TemplateError("'SL. No.' header not found")
    top = sl.row
    bottom = top
    for rng in ws.merged_cells.ranges:
        if rng.min_row == top and rng.min_col == sl.column:
            bottom = rng.max_row
    labels = {c.column: _text(c.value).lower() for c in ws[top] if c.value is not None}

    def col_for(pattern: str) -> int | None:
        for col, text in labels.items():
            if re.search(pattern, text):
                return col
        return None

    col_emp = col_for(r"emp|staff\s*id|id\b")
    col_name = col_for(r"name")
    col_mobile = col_for(r"mobile|phone|contact|cell")
    if col_emp is None or col_name is None:
        raise TemplateError("Header must contain 'EmpID' and 'Name of the Faculty' columns")
    first_slot_col = max(c for c in (sl.column, col_emp, col_name, col_mobile) if c) + 1
    slot_cols = [col for col in range(first_slot_col, ws.max_column + 1)
                 if ws.cell(top, col).value is not None]
    if not slot_cols:
        raise TemplateError("No date/slot columns found to the right of the faculty columns")

    # Identify header rows by their contents (falls back to template order).
    rows = list(range(top, bottom + 1))
    sample = slot_cols[0]
    kinds: dict[str, int] = {}
    for r in rows:
        v = _text(ws.cell(r, sample).value).upper()
        if v in ("AM", "PM", "FN", "AN"):
            kinds.setdefault("session", r)
        elif v[:3] in DAY_NAMES:
            kinds.setdefault("day", r)
        elif re.search(r"\d{1,2}[.:]\d{2}\s*-\s*\d{1,2}[.:]\d{2}", v):
            kinds.setdefault("time", r)
        elif re.search(r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}", v) or isinstance(ws.cell(r, sample).value, (dt.date, dt.datetime)):
            kinds.setdefault("date", r)
    defaults = dict(zip(["date", "session", "time", "day"], rows + [rows[-1]] * 4))
    for k, r in defaults.items():
        kinds.setdefault(k, r)

    data_start = bottom + 1
    data_end = data_start - 1
    r = data_start
    while r <= ws.max_row and any(ws.cell(r, c).value is not None for c in (sl.column, col_emp, col_name)):
        data_end = r
        r += 1
    if data_end < data_start:  # blank template: styled but empty rows
        r = data_start
        while r <= ws.max_row and ws.cell(r, col_name).border.left.style:
            data_end = r
            r += 1
    data_end = max(data_end, data_start)

    footer_start = None
    for r in range(data_end + 1, ws.max_row + 1):
        if any(ws.cell(r, c).value is not None for c in range(1, ws.max_column + 1)):
            footer_start = r
            break

    return _Layout(ws, top, bottom, kinds["date"], kinds["session"], kinds["time"], kinds["day"],
                   sl.column, col_emp, col_name, col_mobile, slot_cols, data_start, data_end,
                   footer_start, ws.max_row)


# ---------------------------------------------------------------- footer move

@dataclass
class _Block:
    cells: dict[tuple[int, int], object]   # (row_offset, col) -> cell copy source data
    merges: list[tuple[int, int, int, int]]  # offsets
    heights: dict[int, float | None]


def _capture_footer(lay: _Layout) -> _Block | None:
    ws = lay.ws
    if lay.footer_start is None:
        return None
    start, end = lay.footer_start, ws.max_row
    cells = {}
    for r in range(start, end + 1):
        for c in range(1, ws.max_column + 1):
            cell = ws.cell(r, c)
            if cell.value is not None or cell.has_style:
                cells[(r - start, c)] = (cell.value, copy(cell.font), copy(cell.fill), copy(cell.border),
                                         copy(cell.alignment), cell.number_format)
    merges = []
    for rng in list(ws.merged_cells.ranges):
        if rng.min_row >= start:
            merges.append((rng.min_row - start, rng.min_col, rng.max_row - start, rng.max_col))
            ws.unmerge_cells(str(rng))
    heights = {r - start: ws.row_dimensions[r].height for r in range(start, end + 1)}
    # wipe the old footer area
    for r in range(start, end + 1):
        for c in range(1, ws.max_column + 1):
            cell = ws.cell(r, c)
            cell.value = None
            cell.style = "Normal"
        ws.row_dimensions[r].height = None
    return _Block(cells, merges, heights)


def _place_footer(ws: Worksheet, block: _Block, start: int, data_start: int, data_end: int) -> None:
    for (ro, c), (value, font, fill, border, align, numfmt) in block.cells.items():
        cell = ws.cell(start + ro, c)
        if isinstance(value, str) and value.startswith("="):
            col = get_column_letter(c)
            # point every range in a count formula at the new faculty rows
            value = re.sub(r"\$?([A-Z]{1,3})\$?\d+:\$?[A-Z]{1,3}\$?\d+",
                           lambda m: f"{m.group(1)}{data_start}:{m.group(1)}{data_end}", value)
        cell.value = value
        cell.font, cell.fill, cell.border, cell.alignment, cell.number_format = font, fill, border, align, numfmt
    for r1, c1, r2, c2 in block.merges:
        ws.merge_cells(start_row=start + r1, start_column=c1, end_row=start + r2, end_column=c2)
    for ro, h in block.heights.items():
        ws.row_dimensions[start + ro].height = h


# ---------------------------------------------------------------- main

def fill_template(template: bytes, req: AllocationRequest, assignments: list[Assignment],
                  options: ExportOptions | None = None) -> tuple[bytes, ExportReport]:
    opts = options or ExportOptions()
    report = ExportReport(ok=True)
    wb = load_workbook(io.BytesIO(template))
    original_sheets = list(wb.sheetnames)
    ws = _find_table_sheet(wb, opts.sheet)
    lay = _detect(ws)

    # ---- what goes in: slots (in time order) and faculty rows
    exams = {e.exam_id: e for e in req.exams}
    slots: list[tuple[str, Slot]] = sorted(
        ((e.exam_id, s) for e in req.exams for s in e.slots),
        key=lambda x: (x[1].date, to_minutes(x[1].start), x[0]))
    dept = req.department.strip().casefold()
    faculty = [f for f in req.faculty if f.department.strip().casefold() == dept]
    codes = {f.emp_code for f in faculty}
    for a in assignments:
        if a.emp_code not in codes:
            raise TemplateError(f"Assignment for {a.emp_code} who is not in the {req.department} faculty list")

    # ---- columns: reuse template slot columns, add more if needed, hide spare
    tpl_cols = list(lay.slot_cols)
    cols = tpl_cols[: len(slots)]
    next_col = (tpl_cols[-1] + 1) if tpl_cols else lay.col_name + 1
    sample_rows = list(range(lay.header_top, lay.header_bottom + 1)) + [lay.data_start]
    while len(cols) < len(slots):
        src = tpl_cols[(len(cols)) % len(tpl_cols)]
        for r in sample_rows:
            _copy_style(ws.cell(r, src), ws.cell(r, next_col))
        ws.column_dimensions[get_column_letter(next_col)].width = \
            ws.column_dimensions[get_column_letter(src)].width or 16
        cols.append(next_col)
        next_col += 1
    if len(slots) > len(tpl_cols):
        report.warnings.append(f"Template has {len(tpl_cols)} slot columns; added "
                               f"{len(slots) - len(tpl_cols)} more with the same styles")
    # Spare slot columns are emptied now; hidden at the end (see _hide_spare).
    spare_cols = tpl_cols[len(slots):]
    for spare in spare_cols:
        for r in range(lay.header_top, lay.data_end + 1):
            ws.cell(r, spare).value = None

    # The √ style: copied from a cell that already holds a mark in the template
    # (some empty template cells are plain Times 11, the marks are not).
    tick_src = None
    for r in range(lay.data_start, lay.data_end + 1):
        for c in tpl_cols:
            if _text(ws.cell(r, c).value):
                tick_src = ws.cell(r, c)
                break
        if tick_src:
            break
    if tick_src is None:  # blank template: use the most common centred style in slot columns
        centred = [ws.cell(lay.data_start, c) for c in tpl_cols
                   if ws.cell(lay.data_start, c).alignment.horizontal == "center"]
        tick_src = centred[0] if centred else None

    # data-row style per column (fill/border from the first template faculty row)
    col_style_src = {c: ws.cell(lay.data_start, c) for c in range(1, next_col)}
    data_styles = {}
    for c, s in col_style_src.items():
        if not s.has_style or c in spare_cols:
            continue
        font, align = copy(s.font), copy(s.alignment)
        if c in cols and tick_src is not None:
            font, align = copy(tick_src.font), copy(tick_src.alignment)
        data_styles[c] = (font, copy(s.fill), copy(s.border), align, s.number_format)
    row_height = ws.row_dimensions[lay.data_start].height

    # ---- header values
    for (exam_id, s), c in zip(slots, cols):
        ws.cell(lay.row_date, c).value = s.date.strftime("%d.%m.%y")
        ws.cell(lay.row_session, c).value = _session_mark(s)
        ws.cell(lay.row_time, c).value = time_range(s.start, s.end)
        ws.cell(lay.row_day, c).value = DAY_NAMES[s.date.weekday()]

    # ---- move footer out of the way, rewrite faculty rows, put footer back
    footer_gap = (lay.footer_start - lay.data_end - 1) if lay.footer_start else 1
    block = _capture_footer(lay)
    old_rows = lay.data_end - lay.data_start + 1
    for r in range(lay.data_start, lay.data_start + max(old_rows, len(faculty))):
        for c in range(1, next_col):
            cell = ws.cell(r, c)
            cell.value = None
            if r - lay.data_start >= len(faculty):
                cell.style = "Normal"
        if r - lay.data_start >= len(faculty):
            ws.row_dimensions[r].height = None

    marks: dict[tuple[str, str], str] = {}
    for a in assignments:
        k = (a.emp_code, f"{a.exam_id}::{a.slot_id}")
        mark = ROLE_MARKS.get(a.role.strip().lower(), a.role[:3].upper())
        marks[k] = mark if k not in marks else marks[k] + "/" + mark
    slot_keys = [f"{eid}::{s.slot_id}" for eid, s in slots]

    for i, f in enumerate(faculty):
        r = lay.data_start + i
        for c, (font, fill, border, align, numfmt) in data_styles.items():
            cell = ws.cell(r, c)
            cell.font, cell.fill, cell.border, cell.alignment, cell.number_format = \
                copy(font), copy(fill), copy(border), copy(align), numfmt
        ws.row_dimensions[r].height = row_height
        ws.cell(r, lay.col_sl).value = i + 1
        ws.cell(r, lay.col_emp).value = _as_number_if_digits(f.emp_code)
        ws.cell(r, lay.col_name).value = f.name
        if lay.col_mobile:
            ws.cell(r, lay.col_mobile).value = _as_number_if_digits(f.contact) if f.contact else None
        for key, c in zip(slot_keys, cols):
            if (f.emp_code, key) in marks:
                ws.cell(r, c).value = marks[(f.emp_code, key)]

    data_end = lay.data_start + max(len(faculty), 1) - 1
    footer_at = data_end + 1 + footer_gap
    if block:
        _place_footer(ws, block, footer_at, lay.data_start, data_end)
        _fill_footer(ws, footer_at, slots, exams, opts, report)
        _extend_count_row(ws, footer_at, cols, lay.data_start, data_end)
    if spare_cols:
        _hide_spare(ws, spare_cols, footer_at if block else None, lay.header_top, data_end)
        report.warnings.append(f"{len(spare_cols)} unused slot column(s) removed from view")

    # ---- title: keep the template text, refresh the date range in brackets
    _update_title(ws, lay, slots, opts)

    out = io.BytesIO()
    wb.save(out)
    data = out.getvalue()
    _verify(data, original_sheets, ws.title, lay, faculty, slots, cols, marks, report)
    return data, report


def _footer_rows(ws: Worksheet, start: int) -> dict[str, int]:
    found = {}
    for r in range(start, ws.max_row + 1):
        for c in range(1, ws.max_column + 1):
            t = _text(ws.cell(r, c).value).lower()
            for key, pat in (("program", r"^program"), ("timings", r"assessment\s*timing|exam\s*timing"),
                             ("reporting", r"reporting\s*time"), ("duty", r"duty\s*time"),
                             ("venue", r"venue")):
                if key not in found and re.search(pat, t):
                    found[key] = (r, c)
    return found


def _value_blocks(ws: Worksheet, row: int, label_col: int) -> list[int]:
    """Left-most column of each value box to the right of a footer label."""
    starts = sorted(rng.min_col for rng in ws.merged_cells.ranges
                    if rng.min_row == row and rng.min_col > label_col)
    return starts or [label_col + 1]


def _fill_footer(ws, start, slots, exams, opts: ExportOptions, report: ExportReport) -> None:
    rows = _footer_rows(ws, start)
    timings = sorted({(s.start, s.end) for _, s in slots}, key=lambda t: to_minutes(t[0]))
    if "program" in rows and opts.program:
        r, c = rows["program"]
        ws.cell(r, _value_blocks(ws, r, c)[0]).value = opts.program
    for key in ("timings", "reporting", "duty"):
        if key not in rows:
            continue
        r, c = rows[key]
        boxes = _value_blocks(ws, r, c)
        if key == "timings" and len(timings) > len(boxes):
            report.warnings.append(f"{len(timings)} different slot timings but the footer has room for "
                                   f"{len(boxes)}; only the first {len(boxes)} are listed")
        for i, col in enumerate(boxes):
            if i >= len(timings):
                ws.cell(r, col).value = None
                continue
            s, e = timings[i]
            rep = to_minutes(s) - opts.reporting_minutes_before
            rep_txt = " ".join(_clock(rep))
            if key == "timings":
                ws.cell(r, col).value = time_range(s, e)
            elif key == "reporting":
                ws.cell(r, col).value = rep_txt
            else:
                ws.cell(r, col).value = f"{_clock(rep)[0]}-{time_range(s, e).split('-')[1]}"
    if "venue" in rows:
        r, c = rows["venue"]
        venue = opts.venue or ", ".join(dict.fromkeys(s.venue for _, s in slots if s.venue))
        if venue:
            ws.cell(r, _value_blocks(ws, r, c)[0]).value = venue


def _extend_count_row(ws, start, cols, data_start, data_end) -> None:
    """The template has a count formula under some slot columns; give every slot one."""
    for r in range(start, ws.max_row + 1):
        pattern = None
        for c in cols:
            v = ws.cell(r, c).value
            if isinstance(v, str) and v.startswith("=") and "COUNTA" in v.upper():
                pattern = (c, v)
                break
        if not pattern:
            continue
        src_col, formula = pattern
        src_letter = get_column_letter(src_col)
        for c in cols:
            letter = get_column_letter(c)
            new = re.sub(rf"\b{src_letter}(\d+)", lambda m: f"{letter}{m.group(1)}", formula)
            new = re.sub(r"([A-Z]{1,3})\d+:([A-Z]{1,3})\d+", lambda m: f"{letter}{data_start}:{letter}{data_end}", new)
            ws.cell(r, c).value = new
            _copy_style(ws.cell(r, src_col), ws.cell(r, c))
        return


def _hide_spare(ws, spare_cols, footer_at, header_top, data_end) -> None:
    """Hide unused slot columns, but never hide the last visible column of a
    footer box that holds text (e.g. the M:N timing box, where M is ~0 wide).
    A column kept for that reason is shown blank above the footer."""
    def visible(c: int, hidden: set[int]) -> bool:
        w = ws.column_dimensions[get_column_letter(c)].width
        return c not in hidden and (w is None or w >= 1)

    boxes = []
    if footer_at:
        for rng in ws.merged_cells.ranges:
            if rng.min_row >= footer_at and _text(ws.cell(rng.min_row, rng.min_col).value):
                boxes.append(range(rng.min_col, rng.max_col + 1))
    hidden: set[int] = set()
    for c in spare_cols:
        trial = hidden | {c}
        if all(any(visible(x, trial) for x in box) for box in boxes if c in box):
            hidden = trial
    for c in spare_cols:
        if c in hidden:
            ws.column_dimensions[get_column_letter(c)].hidden = True
        else:
            for r in range(header_top, data_end + 1):
                ws.cell(r, c).style = "Normal"


def _update_title(ws, lay: _Layout, slots, opts: ExportOptions) -> None:
    title_cell = None
    for r in range(1, lay.header_top):
        for c in range(1, ws.max_column + 1):
            v = ws.cell(r, c).value
            if isinstance(v, str) and "invigilation" in v.lower() and "duty" in v.lower() and len(v) > 30:
                title_cell = ws.cell(r, c)
                break
        if title_cell:
            break
    if title_cell is None:
        return
    if opts.title:
        title_cell.value = opts.title
        return
    if slots and "(" in title_cell.value:
        first, last = slots[0][1].date, slots[-1][1].date
        rng = first.strftime("%d.%m.%Y") if first == last else \
            f"{first.strftime('%d.%m.%Y')} - {last.strftime('%d.%m.%Y')}"
        title_cell.value = re.sub(r"\([^()]*\)\s*$", f"({rng})", title_cell.value.rstrip())


def _verify(data, original_sheets, sheet, lay, faculty, slots, cols, marks, report: ExportReport) -> None:
    wb = load_workbook(io.BytesIO(data))
    ws = wb[sheet]
    if wb.sheetnames == original_sheets:
        report.checks.append("Sheet names and order unchanged")
    else:
        report.ok = False
        report.checks.append("Sheet names changed")
    ticks = 0
    for i, f in enumerate(faculty):
        r = lay.data_start + i
        if _text(ws.cell(r, lay.col_name).value) != f.name.strip():
            report.ok = False
            report.checks.append(f"Row {r}: expected {f.name}")
        ticks += sum(1 for c in cols if ws.cell(r, c).value not in (None, ""))
    expected = len(marks)
    if ticks == expected:
        report.checks.append(f"{ticks} duty marks written for {len(faculty)} faculty across {len(slots)} slots")
    else:
        report.ok = False
        report.checks.append(f"Duty marks mismatch: wrote {ticks}, expected {expected}")
    dates_ok = all(ws.cell(lay.row_date, c).value == s.date.strftime("%d.%m.%y") for (_, s), c in zip(slots, cols))
    report.checks.append("Header dates match the exam slots" if dates_ok else "Header dates DO NOT match")
    report.ok &= dates_ok
    if ws._images:
        report.checks.append("Logo kept")
