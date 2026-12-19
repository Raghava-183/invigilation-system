# Smart Invigilation Duty Allocation

Allocates exam invigilation duties to faculty of one department, based on
their individual timetables.

## Allocation rules (confirmed)

1. Only faculty of the selected department. Exempted faculty never get automatic duties.
2. While a year is writing its exam, **that year's classes are cancelled**, so the
   teachers of that year are free and are chosen **first**.
3. Other faculty are used only when more invigilators are still needed, and only when
   their timetable is free for that slot.
4. A class that still runs must leave a **30-minute gap** before and after the duty
   (exactly 30 minutes is allowed).
5. At most **one duty per session**: with 4 slots a day, one morning and one afternoon duty at most.
6. Among people in the same group, the one with fewer duties so far (previous + current) is chosen first;
   ties go to the lighter teaching load, then random.
7. A missing or incomplete timetable is never treated as "free".
8. If a slot can't be filled, the shortage is shown with the reason each person was rejected.
   Invalid duties are never created to make up numbers.

## Excel output

The download fills the prescribed sheet exactly: logo, title (date range refreshed), header rows
(date / AM-PM / time / day per slot), one row per faculty with √ under each duty, footer
timings, staff reporting time (30 min before), duty time and venue, and the count row.
More faculty → rows added in the same style and the footer moves down. More slots → columns added
in the same style. Fewer slots → spare columns hidden. A different template can be uploaded
on the Allocation screen; the layout is detected from its 'SL. No.' header.
The download is refused while any duty clashes, and the file is re-opened and checked before it is sent.

## Project layout

```
backend/engine/   allocation engine (pure Python) – rules live in allocator.py
backend/main.py   FastAPI app: /api/health, /api/demo, /api/allocate, /api/validate, /api/export
backend/excel_out/ fills the prescribed duty-list template (default_template.xlsx = your I B.Tech sheet, emptied)
backend/tables.py database tables (Postgres on Vercel, SQLite locally)
api/index.py      Vercel entrypoint
frontend/         React (Vite) web app
tests/            automated tests for every rule
```

## Run on your laptop (Windows)

```bat
:: backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt uvicorn pytest httpx
uvicorn backend.main:app --reload --port 8000

:: frontend (second terminal)
cd frontend
npm install
npm run dev
```
Open http://localhost:5173. Run tests with `pytest`.

## Deploy to Vercel

1. Push this folder to a GitHub repository.
2. On vercel.com → **Add New → Project** → import the repository. Keep the root directory
   as the repository root. `vercel.json` already sets the build and the `/api` routing.
3. **Storage → Marketplace → Neon (Postgres)** → connect it to the project. Vercel adds
   `DATABASE_URL` automatically. (Not used by the screens yet. It will be needed once uploads are saved.)
4. Deploy. Check `https://<your-app>.vercel.app/api/health` returns `{"status":"ok"}`.

## Status

| Phase | State |
|---|---|
| 1 Architecture & setup | Done |
| 7 Allocation engine | Done, tested |
| 8–9 Manual edits, lock, clash re-validation | Basic version done |
| 3–5 Faculty / timetable / exemption Excel upload | Waiting for sample files |
| 10 Fill prescribed output template | Done, tested (your I B.Tech duty-list sheet) |
| 2 Login, 11 Reports & history, 13 Backup, 15 Desktop (Tauri) | Next |
