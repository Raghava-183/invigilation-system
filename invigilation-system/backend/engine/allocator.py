"""Smart invigilation allocation engine.

Confirmed rules
---------------
1. Only faculty of the selected department; exempted faculty never get
   automatic duties.
2. While a class (e.g. "I BCA") is writing its exam, that class's periods
   are cancelled. A period of class C on an exam date is treated as
   cancelled when it overlaps any exam *session window* (first slot start
   -> last slot end) of class C on that date. Every other period - including
   periods with no class name - still runs.
3. A running class blocks a slot if it overlaps it or leaves less than
   `gap_minutes` (default 30) before/after. Exactly 30 minutes is allowed.
4. Faculty with a fixed number of duties (e.g. Dr. = 2) are given them
   first and never more. Then faculty who teach a writing class, then others.
5. At most `max_duties_per_session` (default 1) duty per session, so a
   4-slot day gives one morning + one afternoon duty at most. Duties must
   not overlap and also keep the 30-minute gap.
6. Within the same priority group, the faculty member with fewer duties
   (previous + current) is chosen first; ties are broken by lighter
   teaching load, then randomly.
7. A missing or incomplete timetable never counts as "free".
8. Shortages are reported with the reason each remaining person was
   rejected. Invalid allocations are never created to fill a number.
"""
from __future__ import annotations

import datetime as dt
import random
from collections import defaultdict
from dataclasses import dataclass, field

from .models import (
    DAYS,
    AllocationRequest,
    AllocationResult,
    Assignment,
    ClassPeriod,
    Exam,
    Faculty,
    FacultyStat,
    Issue,
    Rejection,
    Slot,
    SlotResult,
    fmt,
    to_minutes,
)


def _norm(text: str) -> str:
    return " ".join(str(text).split()).casefold()


def _slot_key(exam_id: str, slot_id: str) -> str:
    return f"{exam_id}::{slot_id}"


@dataclass
class _Duty:
    uid: int
    slot_key: str | None
    date: dt.date
    session: str  # normalised
    session_label: str
    start: int
    end: int
    label: str


@dataclass
class _SlotRef:
    exam: Exam
    slot: Slot
    key: str
    start: int = field(init=False)
    end: int = field(init=False)

    def __post_init__(self) -> None:
        self.start = to_minutes(self.slot.start)
        self.end = to_minutes(self.slot.end)


class _Context:
    def __init__(self, req: AllocationRequest):
        self.req = req
        self.gap = req.gap_minutes
        self.max_per_session = max(1, req.max_duties_per_session)
        self.dept = _norm(req.department)
        self.faculty: dict[str, Faculty] = {f.emp_code: f for f in req.faculty}
        self.warnings: list[str] = []

        seen: set[str] = set()
        for f in req.faculty:
            if f.emp_code in seen:
                self.warnings.append(f"Duplicate employee code {f.emp_code} in faculty list")
            seen.add(f.emp_code)

        self.periods: dict[str, list[ClassPeriod]] = defaultdict(list)
        for p in req.timetable:
            if p.emp_code not in self.faculty:
                self.warnings.append(
                    f"Timetable row for unknown employee code {p.emp_code} ignored"
                )
                continue
            self.periods[p.emp_code].append(p)

        self.slots: dict[str, _SlotRef] = {}
        for exam in req.exams:
            for s in exam.slots:
                ref = _SlotRef(exam, s, _slot_key(exam.exam_id, s.slot_id))
                self.slots[ref.key] = ref

        # (date, class, session) -> session window; then (date, class) -> windows
        windows: dict[tuple[dt.date, str, str], list[int]] = {}
        for ref in self.slots.values():
            for cname in ref.exam.classes:
                k = (ref.slot.date, cname, _norm(ref.slot.session))
                if k in windows:
                    windows[k][0] = min(windows[k][0], ref.start)
                    windows[k][1] = max(windows[k][1], ref.end)
                else:
                    windows[k] = [ref.start, ref.end]
        self.exam_windows: dict[tuple[dt.date, str], list[tuple[int, int]]] = defaultdict(list)
        for (d, cname, _), (a, b) in windows.items():
            self.exam_windows[(d, cname)].append((a, b))

        other = [f for f in req.faculty if _norm(f.department) != self.dept]
        if other:
            self.warnings.append(
                f"{len(other)} faculty from other departments were excluded"
            )

    # ---------- helpers ----------
    def in_department(self, f: Faculty) -> bool:
        return _norm(f.department) == self.dept

    def classes_taught(self, emp: str) -> list[str]:
        return sorted({p.class_name for p in self.periods.get(emp, []) if p.class_name})

    def weekly_periods(self, emp: str) -> int:
        return len(self.periods.get(emp, []))

    def timetable_status(self, f: Faculty) -> str:
        if f.timetable_verified is False:
            return "incomplete"
        if f.timetable_verified is None and not self.periods.get(f.emp_code):
            return "missing"
        return "ok"

    def class_cancelled(self, p: ClassPeriod, day: dt.date) -> bool:
        a, b = to_minutes(p.start), to_minutes(p.end)
        if not p.class_name:
            return False
        return any(a < we and ws < b for ws, we in self.exam_windows.get((day, p.class_name), []))

    def _gap_problem(self, a1: int, b1: int, a2: int, b2: int) -> str | None:
        """None if fine, else 'overlap' or 'gap:<minutes>'."""
        if a1 < b2 and a2 < b1:
            return "overlap"
        gap = a2 - b1 if b1 <= a2 else a1 - b2
        if gap < self.gap:
            return f"gap:{gap}"
        return None

    # ---------- the core check ----------
    def check(
        self,
        f: Faculty,
        ref: _SlotRef,
        duties: dict[str, list[_Duty]],
        manual: bool,
        skip_uid: int | None = None,
    ) -> tuple[list[str], list[str]]:
        errors: list[str] = []
        warnings: list[str] = []

        if not self.in_department(f):
            errors.append(f"Belongs to {f.department}, not {self.req.department}")
        if f.exempt:
            (warnings if manual else errors).append("Exempted from invigilation")

        status = self.timetable_status(f)
        if status == "incomplete":
            errors.append("Timetable marked incomplete – cannot confirm free")
        elif status == "missing":
            errors.append("No timetable data – cannot confirm free")

        day = ref.slot.date
        weekday = DAYS[day.weekday()]
        for p in self.periods.get(f.emp_code, []):
            if p.day != weekday or self.class_cancelled(p, day):
                continue
            prob = self._gap_problem(to_minutes(p.start), to_minutes(p.end), ref.start, ref.end)
            if prob is None:
                continue
            what = " ".join(x for x in (p.class_name or "class not stated", p.section, p.subject) if x)
            when = f"{p.start}-{p.end}"
            if prob == "overlap":
                errors.append(f"Has class ({what}) {when}")
            else:
                errors.append(
                    f"Only {prob[4:]} min gap with class ({what}) {when}; needs {self.gap}"
                )

        session = _norm(ref.slot.session)
        same_session = 0
        for d in duties.get(f.emp_code, []):
            if d.uid == skip_uid or d.date != day:
                continue
            if d.slot_key == ref.key:
                errors.append("Already assigned to this slot")
                continue
            if d.session == session:
                same_session += 1
            prob = self._gap_problem(d.start, d.end, ref.start, ref.end)
            if prob == "overlap":
                errors.append(f"Overlaps another duty ({d.label} {fmt(d.start)}-{fmt(d.end)})")
            elif prob:
                errors.append(
                    f"Only {prob[4:]} min gap with duty ({d.label} {fmt(d.start)}-{fmt(d.end)})"
                )
        if same_session >= self.max_per_session:
            errors.append(f"Already has a duty in the {ref.slot.session} session")

        if f.fixed_duties is not None:
            # When re-checking a whole list, only earlier duties count, so the
            # warning lands on the duty that went over the limit.
            total = sum(1 for d in duties.get(f.emp_code, [])
                        if d.slot_key != ref.key and (skip_uid is None or d.uid < skip_uid))
            if total >= f.fixed_duties:
                (warnings if manual else errors).append(
                    f"Already has {total} duties (limit {f.fixed_duties})")

        return errors, warnings


class _Ledger:
    """Keeps every duty per faculty so all checks see the full picture."""

    def __init__(self) -> None:
        self.by_emp: dict[str, list[_Duty]] = defaultdict(list)
        self._uid = 0

    def add(self, emp: str, **kw) -> int:
        self._uid += 1
        self.by_emp[emp].append(_Duty(uid=self._uid, **kw))
        return self._uid

    def add_slot(self, emp: str, ref: _SlotRef) -> int:
        return self.add(
            emp,
            slot_key=ref.key,
            date=ref.slot.date,
            session=_norm(ref.slot.session),
            session_label=ref.slot.session,
            start=ref.start,
            end=ref.end,
            label=f"{ref.exam.name} {ref.slot.name or ref.slot.slot_id}".strip(),
        )


def _seed_existing(ctx: _Context, ledger: _Ledger) -> None:
    for e in ctx.req.existing_duties:
        ledger.add(
            e.emp_code,
            slot_key=None,
            date=e.date,
            session=_norm(e.session),
            session_label=e.session,
            start=to_minutes(e.start),
            end=to_minutes(e.end),
            label=e.label,
        )


def allocate(req: AllocationRequest) -> AllocationResult:
    ctx = _Context(req)
    ledger = _Ledger()
    _seed_existing(ctx, ledger)
    rng = random.Random(req.seed)

    assignments: list[Assignment] = []
    issues: list[Issue] = []
    current: dict[str, int] = defaultdict(int)

    # 1. Locked assignments stay exactly as they are; they are still checked.
    for a in req.locked:
        key = _slot_key(a.exam_id, a.slot_id)
        ref = ctx.slots.get(key)
        f = ctx.faculty.get(a.emp_code)
        if ref is None or f is None:
            issues.append(Issue(exam_id=a.exam_id, slot_id=a.slot_id, emp_code=a.emp_code,
                                errors=["Unknown slot or employee code"], warnings=[]))
            continue
        errs, warns = ctx.check(f, ref, ledger.by_emp, manual=True)
        if errs or warns:
            issues.append(Issue(exam_id=a.exam_id, slot_id=a.slot_id, emp_code=a.emp_code,
                                errors=errs, warnings=warns))
        ledger.add_slot(a.emp_code, ref)
        current[a.emp_code] += 1
        assignments.append(a.model_copy(update={"locked": True, "source": "locked"}))

    # 2. Fill every slot in time order.
    eligible_pool = sorted(
        (f for f in req.faculty if ctx.in_department(f)), key=lambda f: f.emp_code
    )
    ordered =sorted(ctx.slots.values(), key=lambda r: (r.slot.date, r.start, r.exam.exam_id))

    for ref in ordered:
        already = [a for a in assignments if _slot_key(a.exam_id, a.slot_id) == ref.key]
        filled = defaultdict(int)
        for a in already:
            filled[a.role] += 1
        assigned_codes = [a.emp_code for a in already]

        eligible = [
            f for f in eligible_pool
            if f.emp_code not in assigned_codes
            and not ctx.check(f, ref, ledger.by_emp, manual=False)[0]
        ]

        def priority(f: Faculty) -> tuple:
            quota = 0 if f.fixed_duties is not None and current[f.emp_code] < f.fixed_duties else 1
            tier = 0 if set(ref.exam.classes) & set(ctx.classes_taught(f.emp_code)) else 1
            total = f.previous_duties + current[f.emp_code]
            return (quota, tier, total, current[f.emp_code], ctx.weekly_periods(f.emp_code), rng.random())

        eligible.sort(key=priority)

        for role, count in ref.slot.requirements.items():
            need = count - filled[role]
            while need > 0 and eligible:
                f = eligible.pop(0)
                ledger.add_slot(f.emp_code, ref)
                current[f.emp_code] += 1
                filled[role] += 1
                assigned_codes.append(f.emp_code)
                assignments.append(Assignment(exam_id=ref.exam.exam_id, slot_id=ref.slot.slot_id,
                                              emp_code=f.emp_code, role=role))
                need -= 1

    # 3. Re-check the finished allocation so that rejection reasons and the
    #    "eligible alternates" lists reflect the final state, not the moment
    #    each slot was filled. Unknown locked rows are carried over as issues.
    final = validate(req, assignments)
    unknown = [i for i in issues if i.errors == ["Unknown slot or employee code"]]
    if unknown:
        final.issues = unknown + [i for i in final.issues if i not in unknown]
        final.valid = False
    return final


def validate(req: AllocationRequest, assignments: list[Assignment]) -> AllocationResult:
    """Re-check a full (possibly hand-edited) allocation against every rule."""
    ctx = _Context(req)
    ledger = _Ledger()
    _seed_existing(ctx, ledger)
    issues: list[Issue] = []
    current: dict[str, int] = defaultdict(int)
    placed: list[tuple[Assignment, _SlotRef, int]] = []

    for a in assignments:
        ref = ctx.slots.get(_slot_key(a.exam_id, a.slot_id))
        if ref is None or a.emp_code not in ctx.faculty:
            issues.append(Issue(exam_id=a.exam_id, slot_id=a.slot_id, emp_code=a.emp_code,
                                errors=["Unknown slot or employee code"], warnings=[]))
            continue
        uid = ledger.add_slot(a.emp_code, ref)
        current[a.emp_code] += 1
        placed.append((a, ref, uid))

    for a, ref, uid in placed:
        errs, warns = ctx.check(ctx.faculty[a.emp_code], ref, ledger.by_emp,
                                manual=a.source != "auto", skip_uid=uid)
        if errs or warns:
            issues.append(Issue(exam_id=a.exam_id, slot_id=a.slot_id, emp_code=a.emp_code,
                                errors=errs, warnings=warns))

    pool = sorted((f for f in req.faculty if ctx.in_department(f)), key=lambda f: f.emp_code)
    slot_results = []
    for ref in sorted(ctx.slots.values(), key=lambda r: (r.slot.date, r.start, r.exam.exam_id)):
        mine = [a for a, r, _ in placed if r.key == ref.key]
        filled = defaultdict(int)
        for a in mine:
            filled[a.role] += 1
        codes = [a.emp_code for a in mine]
        alternates, rejected = [], []
        for f in pool:
            if f.emp_code in codes:
                continue
            errs, _ = ctx.check(f, ref, ledger.by_emp, manual=False)
            if errs:
                rejected.append(Rejection(emp_code=f.emp_code, name=f.name, reasons=errs))
            else:
                alternates.append(f.emp_code)
        shortage = sum(max(0, n - filled[r]) for r, n in ref.slot.requirements.items())
        slot_results.append(_slot_result(ref, filled, shortage, codes, rejected, alternates[:10]))

    return _finish(ctx, [a for a, _, _ in placed], slot_results, issues, current)


def _slot_result(ref, filled, shortage, assigned, rejected, alternates) -> SlotResult:
    s = ref.slot
    return SlotResult(
        exam_id=ref.exam.exam_id, exam_name=ref.exam.name, classes=list(ref.exam.classes),
        slot_id=s.slot_id, date=s.date, session=s.session, name=s.name,
        start=s.start, end=s.end, venue=s.venue, required=dict(s.requirements),
        filled={r: filled.get(r, 0) for r in s.requirements}, shortage=shortage,
        assigned=list(assigned), rejected=rejected, alternates=alternates,
    )


def _finish(ctx, assignments, slot_results, issues, current) -> AllocationResult:
    stats = [
        FacultyStat(
            emp_code=f.emp_code, name=f.name, teaches_classes=ctx.classes_taught(f.emp_code),
            weekly_periods=ctx.weekly_periods(f.emp_code), previous_duties=f.previous_duties,
            current_duties=current.get(f.emp_code, 0), fixed_duties=f.fixed_duties, exempt=f.exempt,
            timetable_status=ctx.timetable_status(f),
        )
        for f in ctx.req.faculty if ctx.in_department(f)
    ]
    missing = [s.name for s in stats if s.timetable_status != "ok" and not s.exempt]
    warnings = list(ctx.warnings)
    if missing:
        warnings.append("Not given duties because no timetable is linked: " + ", ".join(missing))
    total_req = sum(sum(s.required.values()) for s in slot_results)
    total_short = sum(s.shortage for s in slot_results)
    return AllocationResult(
        assignments=assignments, slots=slot_results, faculty=stats, issues=issues,
        warnings=warnings, total_required=total_req, total_filled=total_req - total_short,
        total_shortage=total_short, valid=not any(i.errors for i in issues),
    )
