"""Tests for every allocation rule (spec section 18 + confirmed rules)."""
import datetime as dt

import pytest

from backend.engine import (
    AllocationRequest, Assignment, ClassPeriod, Exam, ExistingDuty, Faculty, Slot,
    allocate, normalize_year, validate,
)

MON = dt.date(2027, 1, 11)  # a Monday
TUE = dt.date(2027, 1, 12)


def fac(code, dept="CSE", **kw):
    return Faculty(emp_code=code, name=f"Faculty {code}", department=dept, **kw)


def cls(code, start, end, year="II", day="MON", section="A", subject="DS"):
    return ClassPeriod(emp_code=code, day=day, start=start, end=end, class_name=year,
                       section=section, subject=subject)


def free(code, day="SAT"):
    """A harmless class on another day so the timetable is not 'missing'."""
    return cls(code, "09:00", "09:50", year="III", day=day)


def slot(sid, start, end, n=1, date=MON, session="Morning"):
    return Slot(slot_id=sid, date=date, session=session, start=start, end=end,
                requirements={"Invigilator": n})


def four_slot_day(date=MON, n=1, prefix=""):
    return [
        slot(f"{prefix}S1", "09:30", "10:30", n, date, "Morning"),
        slot(f"{prefix}S2", "11:00", "12:00", n, date, "Morning"),
        slot(f"{prefix}S3", "13:30", "14:30", n, date, "Afternoon"),
        slot(f"{prefix}S4", "15:00", "16:00", n, date, "Afternoon"),
    ]


def req(faculty, timetable, slots, year="I", **kw):
    exams = kw.pop("exams", None) or [Exam(exam_id="FA4", name="FA-4", classes=[year], slots=slots)]
    return AllocationRequest(department="CSE", faculty=faculty, timetable=timetable,
                             exams=exams, seed=1, **kw)


def assigned(result, slot_id=None):
    return {a.emp_code for a in result.assignments if slot_id is None or a.slot_id == slot_id}


def reasons(result, slot_id, code):
    for s in result.slots:
        if s.slot_id == slot_id:
            for r in s.rejected:
                if r.emp_code == code:
                    return " | ".join(r.reasons)
    return ""


# 1. Regular class during the exam (class of another year) -> blocked
def test_class_during_exam_blocks():
    r = allocate(req([fac("A")], [cls("A", "09:00", "10:00", year="II")],
                     [slot("S1", "09:30", "10:30")]))
    assert assigned(r) == set()
    assert "Has class" in reasons(r, "S1", "A")
    assert r.total_shortage == 1


# NEW: exam-year class is cancelled -> that teacher is free
def test_exam_year_class_is_cancelled():
    r = allocate(req([fac("A")], [cls("A", "09:30", "10:30", year="I")],
                     [slot("S1", "09:30", "10:30")], year="I"))
    assert assigned(r) == {"A"}


def test_exam_year_class_outside_exam_window_still_runs():
    # Exam only in the morning; afternoon 1st-year class still happens.
    r = allocate(req([fac("A")], [cls("A", "14:00", "15:00", year="I")],
                     [slot("S1", "09:30", "10:30"), slot("S3", "14:00", "15:00", session="Afternoon")]))
    # The afternoon exam window cancels it too, because S3 exists:
    assert "A" in assigned(r, "S3")
    r2 = allocate(req([fac("A")], [cls("A", "12:00", "12:30", year="I")],
                      [slot("S1", "09:30", "10:30"), slot("S2", "11:00", "11:40")]))
    # 12:00 class is outside the morning window (09:30-11:40) and only 20 min after S2
    assert "A" not in assigned(r2, "S2")
    assert "gap" in reasons(r2, "S2", "A")


# 2. Less than 30 minutes gap -> rejected
def test_gap_less_than_30_rejected():
    r = allocate(req([fac("A")], [cls("A", "09:00", "10:05")], [slot("S1", "10:30", "11:30")]))
    assert assigned(r) == set()
    assert "25 min gap" in reasons(r, "S1", "A")


def test_gap_less_than_30_after_duty_rejected():
    r = allocate(req([fac("A")], [cls("A", "11:45", "12:30")], [slot("S1", "10:30", "11:30")]))
    assert assigned(r) == set()


# 3. Exactly 30 minutes -> allowed (both sides)
def test_gap_exactly_30_allowed():
    r = allocate(req([fac("A")], [cls("A", "09:00", "10:00"), cls("A", "12:30", "13:20")],
                     [slot("S1", "10:30", "12:00")]))
    assert assigned(r) == {"A"}


# 4. Existing invigilation duty
def test_existing_duty_blocks():
    existing = [ExistingDuty(emp_code="A", date=MON, session="Morning", start="09:30",
                             end="10:30", label="II yr Mid")]
    r = allocate(req([fac("A"), fac("B")], [free("A"), free("B")],
                     [slot("S1", "09:30", "10:30")], existing_duties=existing))
    assert assigned(r) == {"B"}
    assert "duty" in reasons(r, "S1", "A").lower()


# 5. Exempted faculty
def test_exempt_never_auto_assigned():
    r = allocate(req([fac("A", exempt=True)], [free("A")], [slot("S1", "09:30", "10:30")]))
    assert assigned(r) == set()
    assert "Exempt" in reasons(r, "S1", "A")


# 6. Other department
def test_other_department_never_assigned():
    r = allocate(req([fac("A", dept="ECE"), fac("B")], [free("A"), free("B")],
                     [slot("S1", "09:30", "10:30", n=2)]))
    assert assigned(r) == {"B"}
    assert r.total_shortage == 1
    assert any("other departments" in w for w in r.warnings)


# 7. Exam-year faculty chosen first
def test_exam_year_faculty_prioritised():
    faculty = [fac("A"), fac("B"), fac("C")]
    tt = [cls("A", "09:00", "09:50", year="II", day="SAT"),
          cls("B", "09:00", "09:50", year="I", day="SAT"),
          cls("C", "09:00", "09:50", year="III", day="SAT")]
    r = allocate(req(faculty, tt, [slot("S1", "09:30", "10:30")], year="I"))
    assert assigned(r) == {"B"}


def test_others_used_when_year_faculty_insufficient():
    faculty = [fac("A"), fac("B")]
    tt = [cls("A", "09:00", "09:50", year="I", day="SAT"),
          cls("B", "09:00", "09:50", year="II", day="SAT")]
    r = allocate(req(faculty, tt, [slot("S1", "09:30", "10:30", n=2)], year="I"))
    assert assigned(r) == {"A", "B"}


# 8. Multiple exams overlapping
def test_overlapping_exams_no_double_booking():
    faculty = [fac("A"), fac("B")]
    exams = [
        Exam(exam_id="E1", name="I FA-4", classes=["I"], slots=[slot("X", "09:30", "10:30")]),
        Exam(exam_id="E2", name="II Mid", classes=["II"], slots=[slot("Y", "10:00", "11:00")]),
    ]
    r = allocate(req(faculty, [free("A"), free("B")], [], exams=exams))
    assert len(r.assignments) == 2
    assert assigned(r, "X") != assigned(r, "Y")


def test_two_exams_cancel_both_years():
    exams = [
        Exam(exam_id="E1", name="I FA-4", classes=["I"], slots=[slot("X", "09:30", "10:30")]),
        Exam(exam_id="E2", name="II Mid", classes=["II"],
             slots=[slot("Y", "13:30", "14:30", session="Afternoon")]),
    ]
    # A teaches II yr at 09:30 (cancelled? no – II yr exam is only in the afternoon)
    r = allocate(req([fac("A")], [cls("A", "09:30", "10:30", year="II")], [], exams=exams))
    assert "A" not in assigned(r, "X")
    assert "A" in assigned(r, "Y")


# 9 + 11. Several sessions on one day: one per session, at most morning + afternoon
def test_one_duty_per_session_morning_and_afternoon():
    r = allocate(req([fac("A")], [free("A")], four_slot_day()))
    got = sorted(a.slot_id for a in r.assignments)
    assert len(got) == 2
    assert got[0] in {"S1", "S2"} and got[1] in {"S3", "S4"}
    blocked = [s for s in ("S1", "S2") if s not in got][0]
    assert "Morning session" in reasons(r, blocked, "A")


def test_max_per_session_configurable():
    r = allocate(req([fac("A")], [free("A")], four_slot_day(), max_duties_per_session=2))
    assert len(r.assignments) == 4


# 10. Different dates with different slot counts
def test_different_slot_counts_per_date():
    slots = four_slot_day(MON, prefix="M") + [slot("T1", "10:00", "12:00", date=TUE)]
    faculty = [fac(c) for c in "ABC"]
    r = allocate(req(faculty, [free(c) for c in "ABC"], slots))
    assert r.total_required == 5 and r.total_shortage == 0


# Fairness: duties spread across faculty and previous duties count
def test_workload_balanced():
    faculty = [fac(c) for c in "ABCD"]
    slots = four_slot_day(MON, prefix="M") + four_slot_day(TUE, prefix="T")
    r = allocate(req(faculty, [free(c) for c in "ABCD"], slots))
    counts = {s.emp_code: s.current_duties for s in r.faculty}
    assert max(counts.values()) - min(counts.values()) <= 1


def test_previous_duties_considered():
    faculty = [fac("A", previous_duties=5), fac("B", previous_duties=0)]
    r = allocate(req(faculty, [free("A"), free("B")], [slot("S1", "09:30", "10:30")]))
    assert assigned(r) == {"B"}


# Missing / incomplete timetable never treated as free
def test_missing_timetable_not_free():
    r = allocate(req([fac("A")], [], [slot("S1", "09:30", "10:30")]))
    assert assigned(r) == set()
    assert "No timetable" in reasons(r, "S1", "A")


def test_verified_empty_timetable_is_free():
    r = allocate(req([fac("A", timetable_verified=True)], [], [slot("S1", "09:30", "10:30")]))
    assert assigned(r) == {"A"}


def test_incomplete_timetable_flag():
    r = allocate(req([fac("A", timetable_verified=False)], [free("A")],
                     [slot("S1", "09:30", "10:30")]))
    assert assigned(r) == set()


# 12. Insufficient faculty: partial allocation + reasons + no invalid entries
def test_shortage_reported():
    faculty = [fac("A"), fac("B"), fac("C", exempt=True)]
    tt = [free("A"), cls("B", "09:00", "10:00")]
    r = allocate(req(faculty, tt, [slot("S1", "09:30", "10:30", n=3)]))
    s = r.slots[0]
    assert s.filled == {"Invigilator": 1} and s.shortage == 2
    assert {x.emp_code for x in s.rejected} == {"B", "C"}
    assert validate(req(faculty, tt, [slot("S1", "09:30", "10:30", n=3)]), r.assignments).valid


# 13. Manual assignment that conflicts is flagged
def test_manual_conflict_detected():
    rq = req([fac("A")], [cls("A", "09:00", "10:00")], [slot("S1", "09:30", "10:30")])
    res = validate(rq, [Assignment(exam_id="FA4", slot_id="S1", emp_code="A", source="manual")])
    assert not res.valid
    assert "Has class" in res.issues[0].errors[0]


def test_manual_double_booking_detected():
    rq = req([fac("A")], [free("A")], [slot("S1", "09:30", "10:30"), slot("S2", "10:00", "11:00")])
    res = validate(rq, [Assignment(exam_id="FA4", slot_id="S1", emp_code="A", source="manual"),
                        Assignment(exam_id="FA4", slot_id="S2", emp_code="A", source="manual")])
    assert not res.valid


def test_manual_exempt_is_warning_only():
    rq = req([fac("A", exempt=True)], [free("A")], [slot("S1", "09:30", "10:30")])
    res = validate(rq, [Assignment(exam_id="FA4", slot_id="S1", emp_code="A", source="manual")])
    assert res.valid and res.issues[0].warnings


# 14. Locked assignment survives regeneration
def test_locked_assignment_kept():
    faculty = [fac("A", previous_duties=10), fac("B")]
    lock = [Assignment(exam_id="FA4", slot_id="S1", emp_code="A", locked=True)]
    r = allocate(req(faculty, [free("A"), free("B")], [slot("S1", "09:30", "10:30")], locked=lock))
    assert assigned(r) == {"A"}
    assert r.assignments[0].locked


def test_locked_counts_against_requirement_and_session():
    faculty = [fac("A"), fac("B")]
    lock = [Assignment(exam_id="FA4", slot_id="S1", emp_code="A", locked=True)]
    r = allocate(req(faculty, [free("A"), free("B")],
                     [slot("S1", "09:30", "10:30", n=2), slot("S2", "11:00", "12:00")], locked=lock))
    assert assigned(r, "S1") == {"A", "B"}
    assert assigned(r, "S2") == set()  # both already used in Morning


# Roles
def test_multiple_roles_filled():
    s = Slot(slot_id="S1", date=MON, start="09:30", end="10:30",
             requirements={"Chief Superintendent": 1, "Invigilator": 2})
    r = allocate(req([fac(c) for c in "ABC"], [free(c) for c in "ABC"], [s]))
    roles = sorted(a.role for a in r.assignments)
    assert roles == ["Chief Superintendent", "Invigilator", "Invigilator"]


# Determinism + no invalid output across a bigger random case
def test_result_always_valid_and_reproducible():
    import random
    rnd = random.Random(7)
    faculty = [fac(f"F{i:02d}", previous_duties=rnd.randint(0, 3)) for i in range(30)]
    periods = [("09:00", "09:50"), ("09:50", "10:40"), ("11:00", "11:50"), ("11:50", "12:40"),
               ("13:30", "14:20"), ("14:20", "15:10"), ("15:10", "16:00")]
    tt = []
    for f in faculty:
        years = rnd.sample(["I", "II", "III"], 2)
        for day in ["MON", "TUE", "WED", "THU", "FRI", "SAT"]:
            for p in rnd.sample(periods, 3):
                tt.append(cls(f.emp_code, *p, year=rnd.choice(years), day=day))
    slots = four_slot_day(MON, 6, "M") + four_slot_day(TUE, 6, "T")
    rq = req(faculty, tt, slots)
    r1, r2 = allocate(rq), allocate(rq)
    assert [a.emp_code for a in r1.assignments] == [a.emp_code for a in r2.assignments]
    check = validate(rq, r1.assignments)
    assert check.valid and not check.issues


@pytest.mark.parametrize("raw,expected", [
    ("I B.Tech", "I"), ("1st Year", "I"), ("II-CSE-A", "II"), ("III", "III"),
    ("4", "IV"), ("Second year", "II"), ("IV B.Tech", "IV"),
])
def test_year_normalisation(raw, expected):
    assert normalize_year(raw) == expected


def test_invalid_time_range_rejected():
    with pytest.raises(ValueError):
        slot("S1", "11:00", "10:00")


def test_offered_alternates_never_clash():
    from backend.demo import demo_request
    rq = demo_request()
    r = allocate(rq)
    for s in r.slots:
        for code in s.alternates:
            extra = Assignment(exam_id=s.exam_id, slot_id=s.slot_id, emp_code=code, source="manual")
            assert validate(rq, r.assignments + [extra]).valid, (s.slot_id, code)


# ---------- class-name rules (I BCA, II BCA, I MCA ...) ----------

def test_only_the_writing_class_is_cancelled():
    # I BCA writes; an I MCA class at the same time still runs.
    faculty = [fac("A"), fac("B")]
    tt = [cls("A", "09:00", "09:45", year="I BCA"), cls("B", "09:00", "09:45", year="I MCA")]
    r = allocate(req(faculty, tt, [slot("S1", "09:00", "10:00", n=2)], year="I BCA"))
    assert assigned(r) == {"A"}
    assert "I MCA" in reasons(r, "S1", "B")


def test_several_classes_writing_together():
    faculty = [fac("A"), fac("B")]
    tt = [cls("A", "09:00", "09:45", year="I BCA"), cls("B", "09:00", "09:45", year="I MCA")]
    exams = [Exam(exam_id="E", name="CA", classes=["I BCA", "I MCA"], slots=[slot("S1", "09:00", "10:00", n=2)])]
    r = allocate(req(faculty, tt, [], exams=exams))
    assert assigned(r) == {"A", "B"}


def test_period_without_class_name_is_never_cancelled():
    r = allocate(req([fac("A")], [cls("A", "09:00", "09:45", year="")], [slot("S1", "09:00", "10:00")],
                     year="I BCA"))
    assert assigned(r) == set()
    assert "class not stated" in reasons(r, "S1", "A")


def test_shared_period_needs_all_its_classes_writing():
    # "III BCA PROJECT WORK / I MCA OOP Lab": two rows, only III BCA writes -> still busy
    tt = [cls("A", "13:30", "15:10", year="III BCA"), cls("A", "13:30", "15:10", year="I MCA")]
    r = allocate(req([fac("A")], tt, [slot("S1", "13:30", "14:30", session="Afternoon")], year="III BCA"))
    assert assigned(r) == set()


def test_class_names_normalised():
    p = cls("A", "09:00", "09:45", year="  i   bca ")
    assert p.class_name == "I BCA"
    assert Exam(exam_id="x", name="x", classes=["i bca"], slots=[]).classes == ["I BCA"]


# ---------- Dr. = fixed number of duties ----------

def test_dr_gets_fixed_two_first_and_never_more():
    faculty = [fac("DR", fixed_duties=2), fac("M1"), fac("M2")]
    slots = four_slot_day(MON, n=1, prefix="M") + four_slot_day(TUE, n=1, prefix="T")
    r = allocate(req(faculty, [free(c) for c in ("DR", "M1", "M2")], slots))
    counts = {s.emp_code: s.current_duties for s in r.faculty}
    assert counts["DR"] == 2
    assert counts["M1"] + counts["M2"] == 6
    assert r.total_shortage == 0


def test_dr_limit_leaves_shortage_rather_than_breaking_it():
    r = allocate(req([fac("DR", fixed_duties=2)], [free("DR")],
                     four_slot_day(MON, prefix="M") + four_slot_day(TUE, prefix="T")))
    assert len(r.assignments) == 2 and r.total_shortage == 6
    assert any("limit 2" in x.reasons[0] for s in r.slots for x in s.rejected if "limit" in x.reasons[0])


def test_dr_given_before_exam_class_teachers():
    faculty = [fac("DR", fixed_duties=2), fac("M")]
    tt = [free("DR"), cls("M", "09:00", "09:50", year="I", day="SAT")]
    r = allocate(req(faculty, tt, [slot("S1", "09:30", "10:30")], year="I"))
    assert assigned(r) == {"DR"}


def test_manual_extra_duty_for_dr_is_warning():
    faculty = [fac("DR", fixed_duties=1)]
    rq = req(faculty, [free("DR")], [slot("S1", "09:30", "10:30"),
                                     slot("S3", "13:30", "14:30", session="Afternoon")])
    res = validate(rq, [Assignment(exam_id="FA4", slot_id="S1", emp_code="DR"),
                        Assignment(exam_id="FA4", slot_id="S3", emp_code="DR", source="manual")])
    assert res.valid
    assert any("limit 1" in w for i in res.issues for w in i.warnings)
