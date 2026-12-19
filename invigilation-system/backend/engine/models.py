"""Data models shared by the allocation engine and the API.

Times are "HH:MM" strings (24-hour). Class years are normalised to
Roman numerals "I", "II", "III", "IV" so that "1st Year", "I B.Tech"
and "1" all mean the same thing.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]

_YEAR_WORDS = {"FIRST": "I", "SECOND": "II", "THIRD": "III", "FOURTH": "IV"}
_YEAR_DIGITS = {"1": "I", "2": "II", "3": "III", "4": "IV"}


def normalize_year(value: str) -> str:
    """Turn '1st Year', 'I B.Tech', 'II-CSE-A', '3' into 'I'/'II'/'III'/'IV'."""
    text = str(value).strip().upper()
    for word, roman in _YEAR_WORDS.items():
        if word in text:
            return roman
    m = re.search(r"\b(IV|III|II|I)\b", text.replace("-", " ").replace("_", " "))
    if m:
        return m.group(1)
    m = re.search(r"([1-4])", text)
    if m:
        return _YEAR_DIGITS[m.group(1)]
    return text


def normalize_class(value: str) -> str:
    """'i  bca' -> 'I BCA'. Class names are matched exactly after this."""
    return " ".join(str(value).upper().split())


def to_minutes(value: str) -> int:
    """'09:30' -> 570. Accepts 'H:MM', 'HH:MM', optional AM/PM."""
    text = str(value).strip().upper().replace(".", ":")
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?\s*(AM|PM)?", text)
    if not m:
        raise ValueError(f"Invalid time '{value}'. Use HH:MM, e.g. 09:30")
    h, mi, ampm = int(m.group(1)), int(m.group(2)), m.group(3)
    if ampm == "PM" and h != 12:
        h += 12
    if ampm == "AM" and h == 12:
        h = 0
    if not (0 <= h < 24 and 0 <= mi < 60):
        raise ValueError(f"Invalid time '{value}'")
    return h * 60 + mi


def fmt(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _norm_time(v: str) -> str:
    return fmt(to_minutes(v))


class Faculty(BaseModel):
    emp_code: str
    name: str
    department: str
    designation: str = ""
    contact: str = ""
    exempt: bool = False
    previous_duties: int = 0
    # e.g. 2 for "Dr." faculty: they get up to this many duties and are given
    # them before others; None = no fixed number (based on requirement).
    fixed_duties: int | None = None
    # None = decide from data (no timetable rows -> cannot confirm free).
    # True = verified (even with zero classes). False = flagged incomplete.
    timetable_verified: bool | None = None

    @field_validator("emp_code", "name", "department")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = str(v).strip()
        if not v:
            raise ValueError("must not be blank")
        return v


class ClassPeriod(BaseModel):
    emp_code: str
    day: str
    start: str
    end: str
    class_name: str = ""   # "" = class not stated -> never treated as cancelled
    section: str = ""
    subject: str = ""
    room: str = ""

    @field_validator("day")
    @classmethod
    def _day(cls, v: str) -> str:
        d = str(v).strip().upper()[:3]
        if d not in DAYS:
            raise ValueError(f"Unknown day '{v}'")
        return d

    @field_validator("start", "end")
    @classmethod
    def _time(cls, v: str) -> str:
        return _norm_time(v)

    @field_validator("class_name")
    @classmethod
    def _cls(cls, v: str) -> str:
        return normalize_class(v)

    @model_validator(mode="after")
    def _order(self) -> "ClassPeriod":
        if to_minutes(self.start) >= to_minutes(self.end):
            raise ValueError(f"Class start {self.start} must be before end {self.end}")
        return self


class Slot(BaseModel):
    slot_id: str
    date: dt.date
    session: str = "Morning"
    name: str = ""
    start: str
    end: str
    requirements: dict[str, int] = Field(default_factory=lambda: {"Invigilator": 1})
    venue: str = ""

    @field_validator("start", "end")
    @classmethod
    def _time(cls, v: str) -> str:
        return _norm_time(v)

    @field_validator("requirements")
    @classmethod
    def _req(cls, v: dict[str, int]) -> dict[str, int]:
        for role, n in v.items():
            if n < 0:
                raise ValueError(f"Required count for {role} cannot be negative")
        return v

    @model_validator(mode="after")
    def _order(self) -> "Slot":
        if to_minutes(self.start) >= to_minutes(self.end):
            raise ValueError(f"Slot start {self.start} must be before end {self.end}")
        return self


class Exam(BaseModel):
    exam_id: str
    name: str
    classes: list[str]     # classes writing this exam, e.g. ["I BCA"]
    department: str = ""
    slots: list[Slot]

    @field_validator("classes")
    @classmethod
    def _classes(cls, v: list[str]) -> list[str]:
        return [normalize_class(c) for c in v if str(c).strip()]

    @model_validator(mode="after")
    def _unique_slots(self) -> "Exam":
        ids = [s.slot_id for s in self.slots]
        if len(ids) != len(set(ids)):
            raise ValueError(f"Duplicate slot ids in exam {self.exam_id}")
        return self


class Assignment(BaseModel):
    exam_id: str
    slot_id: str
    emp_code: str
    role: str = "Invigilator"
    locked: bool = False
    source: Literal["auto", "manual", "locked"] = "auto"


class ExistingDuty(BaseModel):
    """A duty already finalised elsewhere (e.g. another exam's allocation)."""
    emp_code: str
    date: dt.date
    session: str
    start: str
    end: str
    label: str = "Existing duty"

    @field_validator("start", "end")
    @classmethod
    def _time(cls, v: str) -> str:
        return _norm_time(v)


class AllocationRequest(BaseModel):
    department: str
    faculty: list[Faculty]
    timetable: list[ClassPeriod]
    exams: list[Exam]
    locked: list[Assignment] = Field(default_factory=list)
    existing_duties: list[ExistingDuty] = Field(default_factory=list)
    gap_minutes: int = 30
    max_duties_per_session: int = 1
    seed: int | None = None


class ValidateRequest(AllocationRequest):
    assignments: list[Assignment]


# ---------- results ----------

class Rejection(BaseModel):
    emp_code: str
    name: str
    reasons: list[str]


class SlotResult(BaseModel):
    exam_id: str
    exam_name: str
    classes: list[str]
    slot_id: str
    date: dt.date
    session: str
    name: str
    start: str
    end: str
    venue: str
    required: dict[str, int]
    filled: dict[str, int]
    shortage: int
    assigned: list[str]
    rejected: list[Rejection]
    alternates: list[str]


class FacultyStat(BaseModel):
    emp_code: str
    name: str
    teaches_classes: list[str]
    weekly_periods: int
    previous_duties: int
    current_duties: int
    fixed_duties: int | None
    exempt: bool
    timetable_status: Literal["ok", "missing", "incomplete"]


class Issue(BaseModel):
    exam_id: str
    slot_id: str
    emp_code: str
    errors: list[str]
    warnings: list[str]


class AllocationResult(BaseModel):
    assignments: list[Assignment]
    slots: list[SlotResult]
    faculty: list[FacultyStat]
    issues: list[Issue]
    warnings: list[str]
    total_required: int
    total_filled: int
    total_shortage: int
    valid: bool
