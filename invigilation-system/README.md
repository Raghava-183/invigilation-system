# Invigilation Duty Allocation (Computer Applications)

A one-page website. Each time:

1. **Upload** the timetable workbook (faculty-wise "Individual" sheet + class sheets),
   the faculty list (Emp ID, Full Name, Designation, Mobile) and, optionally, the duty-list template.
2. **Faculty**: check that each person is linked to their timetable block (names are matched
   automatically), untick anyone not taking duties, set the number of duties for Dr. (default 2).
3. **Exam**: exam name, venue, which classes are writing (I BCA, II BCA, ...), dates and slots
   (default 2 morning + 2 afternoon slots), invigilators per slot.
4. **Duties**: generated allocation, editable (add / remove / lock), then **Download Excel**
   in the CA invigilation duty list format.

Nothing is stored: no login, no database.

## Allocation rules

- Periods of the classes that are writing are treated as cancelled during the exam sessions,
  so their teachers are free. Every other period still runs.
- A running period blocks a slot if it overlaps it or leaves less than 30 minutes before/after.
- At most one duty per session per person (one morning + one afternoon a day).
- Dr. faculty get their fixed number of duties first (default 2) and never more; everyone else
  covers the rest of the requirement, fewest duties first. Teachers of the writing classes come
  before others.
- Faculty without a timetable get no duties unless marked "has no classes".
- Shortages are shown with the reason for every person who was not available.

## Timetable reading

- Faculty blocks: a name, then a "Day / Hour" row with period times (08.15-09.00 ... 03.45-04.30;
  01.30 etc. read as PM), then MON-SAT rows. BREAK / LUNCH columns are skipped; labs merged across
  periods count for every period they cover.
- Class of each cell: matched against the class sheet names (I BCA, II BCA, III BCA, I MCA, II MCA).
  A cell without a class (e.g. "BDA") takes its class from the class sheet with the same subject at the
  same day and time; if none is found it is kept as busy.

## Project layout

```
backend/excel_in/   reads the faculty list and timetable
backend/engine/     allocation rules (allocator.py)
backend/excel_out/  fills the duty-list template (default_template.xlsx)
backend/main.py     API: /api/parse, /api/allocate, /api/validate, /api/export
frontend/           React website
tests/              automated tests
```

## Run locally

```bash
pip install -r requirements.txt uvicorn pytest httpx
uvicorn backend.main:app --port 8000
cd frontend && npm install && npm run dev     # http://localhost:5173
pytest                                        # tests
```

## Vercel

Import the repository, Application Preset **Other**, Root Directory = the folder containing
`vercel.json`. No environment variables are needed.
