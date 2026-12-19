"""Read the faculty list and the faculty timetable workbook.

Faculty list: any sheet with a header row containing "Emp ID" and a
"Name" column (Designation / Mobile optional). A heading such as
"DEPARTMENT OF COMPUTER APPLICATIONS" above the table names the department.

Timetable: one block per faculty member, as in the "Individual" sheet:

    Dr. N. Veeranjaneyulu
    Day / Hour | 08.15-09.00 | 09.00-09.45 | 09.45-10.00 | ...
               |     1       |     2       |   BREAK     | ...
    MON        |             | I MCA DBS   |             | ...
    ...
    SAT

Each cell's class is found by matching the workbook's class sheet names
(I BCA, II BCA, III BCA, I MCA, II MCA). Labs merged across periods count
for every period they cover. A cell with no recognisable class (e.g. "BDA")
is kept as busy and reported.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

from openpyxl import load_workbook

DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
TITLES = {"dr", "mr", "mrs", "ms", "miss", "prof", "smt", "sri", "shri"}
TIME_RE = re.compile(r"(\d{1,2})\s*[.:]\s*(\d{2})\s*(?:[AaPp][Mm])?\s*[-–to]+\s*(\d{1,2})\s*[.:]\s*(\d{2})")
CLASS_FALLBACK_RE = re.compile(r"(?<![A-Z])(IV|III|II|I)\s+([A-Z][A-Z.]{1,})(?![A-Z])")


class ReadError(ValueError):
    pass


def _t(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(str(v).split())


# ---------------------------------------------------------------- faculty list

@dataclass
class FacultyRow:
    emp_code: str
    name: str
    designation: str = ""
    contact: str = ""
    department: str = ""
    exempt: bool = False

    @property
    def is_dr(self) -> bool:
        return bool(re.match(r"\s*dr\b\.?", self.name, re.I))


def read_faculty_list(data: bytes) -> tuple[list[FacultyRow], str, list[str]]:
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception as e:  # noqa: BLE001
        raise ReadError(f"Faculty list is not a readable .xlsx file ({e})") from e
    warnings: list[str] = []
    for ws in wb.worksheets:
        for r in range(1, min(ws.max_row, 40) + 1):
            labels = {c: _t(ws.cell(r, c).value).lower() for c in range(1, ws.max_column + 1)}
            col_emp = next((c for c, t in labels.items() if re.search(r"emp\.?\s*(id|code|no)|employee", t)), None)
            col_name = next((c for c, t in labels.items() if "name" in t), None)
            if not (col_emp and col_name):
                continue
            col_des = next((c for c, t in labels.items() if t.startswith("desig")), None)
            col_mob = next((c for c, t in labels.items() if re.search(r"mobile|phone|contact|cell", t)), None)
            col_dept = next((c for c, t in labels.items() if re.search(r"^dept|department", t)), None)
            col_ex = next((c for c, t in labels.items() if "exempt" in t), None)

            dept = ""
            for rr in range(1, r):
                for c in range(1, ws.max_column + 1):
                    txt = _t(ws.cell(rr, c).value)
                    m = re.search(r"department\s+of\s+(.+)", txt, re.I)
                    if m:
                        dept = m.group(1).strip().title()
            rows: list[FacultyRow] = []
            seen: set[str] = set()
            blank_run = 0
            for rr in range(r + 1, ws.max_row + 1):
                code, name = _t(ws.cell(rr, col_emp).value), _t(ws.cell(rr, col_name).value)
                if not code and not name:
                    blank_run += 1
                    if blank_run >= 3:
                        break
                    continue
                blank_run = 0
                if not name:
                    warnings.append(f"Faculty list row {rr}: Emp ID {code} has no name – skipped")
                    continue
                if not code:
                    warnings.append(f"Faculty list row {rr}: {name} has no Emp ID – skipped")
                    continue
                if code in seen:
                    warnings.append(f"Faculty list: duplicate Emp ID {code} ({name}) – second entry skipped")
                    continue
                seen.add(code)
                ex = _t(ws.cell(rr, col_ex).value).lower() if col_ex else ""
                rows.append(FacultyRow(
                    emp_code=code, name=name,
                    designation=_t(ws.cell(rr, col_des).value) if col_des else "",
                    contact=_t(ws.cell(rr, col_mob).value) if col_mob else "",
                    department=_t(ws.cell(rr, col_dept).value) if col_dept else dept,
                    exempt=ex in ("yes", "y", "true", "1", "exempt", "exempted"),
                ))
            if rows:
                return rows, dept or "Department", warnings
    raise ReadError("Faculty list: could not find a header row with 'Emp ID' and 'Name' columns")


# ---------------------------------------------------------------- timetable

@dataclass
class Period:
    day: str
    start: str
    end: str
    classes: list[str]
    text: str


@dataclass
class Block:
    name: str
    sheet: str
    row: int
    phone: str = ""
    periods: list[Period] = field(default_factory=list)


@dataclass
class TimetableRead:
    blocks: list[Block]
    classes: list[str]
    warnings: list[str]


def _clock(h: int, m: int) -> str:
    if h < 7:  # 01.30 in a college timetable means 1:30 PM
        h += 12
    return f"{h:02d}:{m:02d}"


def _class_finder(known: list[str]):
    if known:
        pats = [(k, re.compile(r"(?<![A-Z])" + r"\s*".join(map(re.escape, k.split())) + r"(?![A-Z])"))
                for k in sorted(known, key=len, reverse=True)]

        def find(text: str) -> list[str]:
            up = text.upper()
            return [k for k, p in pats if p.search(up)]
    else:
        def find(text: str) -> list[str]:
            return sorted({f"{a} {b.rstrip('.')}" for a, b in CLASS_FALLBACK_RE.findall(text.upper())})
    return find


def read_timetable(data: bytes) -> TimetableRead:
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception as e:  # noqa: BLE001
        raise ReadError(f"Timetable is not a readable .xlsx file ({e})") from e

    known = [" ".join(n.upper().split()) for n in wb.sheetnames
             if re.match(r"^\s*(IV|III|II|I)\s+[A-Za-z]", n)]
    find_classes = _class_finder(known)

    def parse_sheet(ws) -> list[Block]:
        merged = {}
        for rng in ws.merged_cells.ranges:
            top = ws.cell(rng.min_row, rng.min_col).value
            for r in range(rng.min_row, rng.max_row + 1):
                for c in range(rng.min_col, rng.max_col + 1):
                    merged[(r, c)] = top

        def val(r, c):
            return _t(merged.get((r, c), ws.cell(r, c).value))

        out: list[Block] = []
        for r in range(1, ws.max_row + 1):
            for c0 in range(1, min(ws.max_column, 6) + 1):
                if not re.match(r"^day\b", _t(ws.cell(r, c0).value), re.I):
                    continue
                raw_name = ""
                for up in (1, 2):  # name: nearest text above the "Day / Hour" cell
                    if r - up >= 1:
                        raw_name = _t(ws.cell(r - up, c0).value)
                        if raw_name:
                            break
                if not raw_name:
                    continue
                phone = "".join(re.findall(r"\d", " ".join(re.findall(r"\(([\d\s]{8,})\)", raw_name))))
                name = re.sub(r"\([^)]*\)", "", raw_name).strip()
                cols = []
                for c in range(c0 + 1, ws.max_column + 1):
                    m = TIME_RE.search(val(r, c))
                    if not m:
                        continue
                    below = val(r + 1, c).lower().replace(" ", "")
                    if "break" in below or "lunch" in below or "break" in val(r, c).lower():
                        continue
                    h1, m1, h2, m2 = map(int, m.groups())
                    cols.append((c, _clock(h1, m1), _clock(h2, m2)))
                if not cols:
                    continue
                block = Block(name=name, sheet=ws.title, row=r - 1, phone=phone)
                for rr in range(r + 1, min(r + 12, ws.max_row) + 1):
                    d = val(rr, c0).upper()[:3]
                    if d not in DAYS:
                        # a new block starts (its own "Day / Hour" cell, not our merged one)
                        if re.match(r"^day\b", _t(ws.cell(rr, c0).value), re.I):
                            break
                        continue
                    for c, a, b in cols:
                        text = val(rr, c)
                        if not text or re.search(r"break|lunch", text.replace(" ", ""), re.I):
                            continue
                        block.periods.append(Period(day=d, start=a, end=b, classes=find_classes(text), text=text))
                out.append(block)
        return out

    all_blocks = [(ws, b) for ws in wb.worksheets for b in parse_sheet(ws)]
    is_class_block = lambda b: any(b.name.upper().startswith(k) for k in known)  # noqa: E731
    class_blocks = [b for _, b in all_blocks if is_class_block(b)]
    personal = {ws.title for ws in wb.worksheets
                if re.search(r"individual|faculty|staff|teacher", ws.title, re.I)}
    blocks = [b for ws, b in all_blocks if not is_class_block(b)
              and (not personal or ws.title in personal)]

    # Class sheets tell us which class a bare subject belongs to ("BDA" -> III BCA).
    index: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for cb in class_blocks:
        cname = next(k for k in sorted(known, key=len, reverse=True) if cb.name.upper().startswith(k))
        for p in cb.periods:
            index.setdefault((p.day, p.start), []).append((cname, _subject_key(p.text)))

    warnings: list[str] = []
    found_classes: set[str] = set(known)
    for b in blocks:
        for p in b.periods:
            if not p.classes:
                key = _subject_key(p.text)
                hits = sorted({c for c, subj in index.get((p.day, p.start), [])
                               if subj and key and (subj in key or key in subj)})
                if len(hits) == 1:
                    p.classes = hits
                    warnings.append(f"{b.name}: '{p.text}' on {p.day} {p.start}-{p.end} has no class name – "
                                    f"taken as {hits[0]} from the {hits[0]} timetable")
                else:
                    warnings.append(f"{b.name}: '{p.text}' on {p.day} {p.start}-{p.end} has no class name – "
                                    "kept as busy")
            found_classes.update(p.classes)

    if not blocks:
        raise ReadError("Timetable: no faculty blocks found (looked for 'Day / Hour' rows with period times)")
    return TimetableRead(blocks=blocks, classes=sorted(found_classes, key=_class_sort), warnings=warnings)


def _subject_key(text: str) -> str:
    """'III BDA Lab' / 'BDA Lab' -> 'bdalab'; class names and roman numerals removed."""
    t = re.sub(r"\([^)]*\)", " ", text.lower())
    t = re.sub(r"\b(iv|iii|ii|i)\b|\b(bca|mca|bsc|bcom|btech|mba)\b", " ", t)
    return re.sub(r"[^a-z]", "", t)


def _class_sort(c: str):
    order = {"I": 1, "II": 2, "III": 3, "IV": 4}
    parts = c.split(" ", 1)
    return (parts[1] if len(parts) > 1 else "", order.get(parts[0], 9))


# ---------------------------------------------------------------- name matching

def _tokens(name: str) -> list[str]:
    n = re.sub(r"\([^)]*\)|\d", " ", name.lower())
    n = re.sub(r"[^a-z]+", " ", n)
    return [t for t in n.split() if t not in TITLES]


def name_score(list_name: str, tt_name: str) -> float:
    a, b = _tokens(list_name), _tokens(tt_name)
    if not a or not b:
        return 0.0
    score, full = 0.0, 0
    for t in b:
        if len(t) > 1 and t in a:
            score += 2
            full += 1
        elif len(t) == 1 and any(x.startswith(t) for x in a):
            score += 0.5
        elif len(t) > 1:
            score -= 1
    return score if full else 0.0


def match_names(list_names: list[str], block_names: list[str], threshold: float = 2.0) -> dict[int, tuple[int, float]]:
    """faculty index -> (block index, score); best pairs first, one-to-one."""
    pairs = sorted(((name_score(f, b), i, j) for i, f in enumerate(list_names)
                    for j, b in enumerate(block_names)), reverse=True)
    used_f, used_b, out = set(), set(), {}
    for s, i, j in pairs:
        if s < threshold:
            break
        if i in used_f or j in used_b:
            continue
        out[i] = (j, s)
        used_f.add(i)
        used_b.add(j)
    return out
