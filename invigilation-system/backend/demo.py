"""Clearly-labelled DEMO data so the screens can be tried before real
Excel files are uploaded. Never used for real allocations."""
import datetime as dt
import random

from .engine.models import AllocationRequest, ClassPeriod, Exam, Faculty, Slot

PERIODS = [("09:00", "09:50"), ("09:50", "10:40"), ("11:00", "11:50"), ("11:50", "12:40"),
           ("13:30", "14:20"), ("14:20", "15:10"), ("15:10", "16:00")]
DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT"]


def demo_request() -> AllocationRequest:
    rnd = random.Random(2027)
    faculty, timetable = [], []
    for i in range(1, 29):
        code = f"DEMO{i:03d}"
        faculty.append(Faculty(
            emp_code=code, name=f"Demo Faculty {i:02d}", department="CSE",
            designation=rnd.choice(["Assistant Professor", "Associate Professor"]),
            exempt=i in (27, 28), previous_duties=rnd.randint(0, 4),
        ))
        if i == 26:  # timetable not uploaded -> must be flagged, not assumed free
            continue
        years = ["I BCA"] if i <= 9 else rnd.sample(["II BCA", "III BCA", "I MCA"], 2)
        if 10 <= i <= 13:
            years = ["I BCA", "II BCA"]
        for day in DAYS:
            for start, end in rnd.sample(PERIODS, 3):
                timetable.append(ClassPeriod(
                    emp_code=code, day=day, start=start, end=end, class_name=rnd.choice(years),
                    section=rnd.choice("ABC"), subject=rnd.choice(["DS", "OOP", "DBMS", "M-II", "PPS"]),
                ))
    faculty.append(Faculty(emp_code="ECE001", name="Demo ECE Faculty", department="ECE"))

    def day_slots(d: dt.date, tag: str, n: int) -> list[Slot]:
        return [
            Slot(slot_id=f"{tag}-S1", date=d, session="Morning", name="Slot 1",
                 start="09:30", end="10:30", requirements={"Invigilator": n}, venue="Block A"),
            Slot(slot_id=f"{tag}-S2", date=d, session="Morning", name="Slot 2",
                 start="11:00", end="12:00", requirements={"Invigilator": n}, venue="Block A"),
            Slot(slot_id=f"{tag}-S3", date=d, session="Afternoon", name="Slot 3",
                 start="13:30", end="14:30", requirements={"Invigilator": n}, venue="Block B"),
            Slot(slot_id=f"{tag}-S4", date=d, session="Afternoon", name="Slot 4",
                 start="15:00", end="16:00", requirements={"Invigilator": n}, venue="Block B"),
        ]

    exam = Exam(exam_id="FA4-I", name="I BCA FA-4", classes=["I BCA"], department="CSE",
                slots=day_slots(dt.date(2027, 1, 11), "D1", 6) + day_slots(dt.date(2027, 1, 12), "D2", 6))
    return AllocationRequest(department="CSE", faculty=faculty, timetable=timetable,
                             exams=[exam], seed=42)
