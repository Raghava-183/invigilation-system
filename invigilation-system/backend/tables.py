"""Core database tables. More tables (reports, history imports, backups)
are added in later phases once the real Excel structures are confirmed."""
import datetime as dt

from sqlalchemy import (
    JSON, Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Department(Base):
    __tablename__ = "departments"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(30), default="viewer")  # super_admin / exam_cell / dept_admin / viewer
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))


class FacultyRow(Base):
    __tablename__ = "faculty"
    __table_args__ = (UniqueConstraint("department_id", "emp_code"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    emp_code: Mapped[str] = mapped_column(String(40), index=True)
    name: Mapped[str] = mapped_column(String(150))
    designation: Mapped[str] = mapped_column(String(100), default="")
    contact: Mapped[str] = mapped_column(String(30), default="")
    exempt: Mapped[bool] = mapped_column(Boolean, default=False)
    exemption_reason: Mapped[str] = mapped_column(String(255), default="")
    timetable_verified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    periods: Mapped[list["TimetableRow"]] = relationship(back_populates="faculty", cascade="all, delete-orphan")


class TimetableRow(Base):
    __tablename__ = "faculty_timetables"
    id: Mapped[int] = mapped_column(primary_key=True)
    faculty_id: Mapped[int] = mapped_column(ForeignKey("faculty.id", ondelete="CASCADE"), index=True)
    day: Mapped[str] = mapped_column(String(3))
    start: Mapped[str] = mapped_column(String(5))
    end: Mapped[str] = mapped_column(String(5))
    year: Mapped[str] = mapped_column(String(5))
    section: Mapped[str] = mapped_column(String(20), default="")
    subject: Mapped[str] = mapped_column(String(100), default="")
    room: Mapped[str] = mapped_column(String(50), default="")
    source_file: Mapped[str] = mapped_column(String(255), default="")
    faculty: Mapped[FacultyRow] = relationship(back_populates="periods")


class Examination(Base):
    __tablename__ = "examinations"
    id: Mapped[int] = mapped_column(primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"))
    name: Mapped[str] = mapped_column(String(150))
    year: Mapped[str] = mapped_column(String(5))
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft / approved
    slots: Mapped[list["ExamSlot"]] = relationship(cascade="all, delete-orphan")


class ExamSlot(Base):
    __tablename__ = "exam_slots"
    __table_args__ = (UniqueConstraint("exam_id", "slot_code"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("examinations.id", ondelete="CASCADE"), index=True)
    slot_code: Mapped[str] = mapped_column(String(40))
    date: Mapped[dt.date] = mapped_column(Date, index=True)
    session: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(40), default="")
    start: Mapped[str] = mapped_column(String(5))
    end: Mapped[str] = mapped_column(String(5))
    requirements: Mapped[dict] = mapped_column(JSON, default=dict)
    venue: Mapped[str] = mapped_column(String(150), default="")


class DutyAllocation(Base):
    __tablename__ = "duty_allocations"
    __table_args__ = (UniqueConstraint("slot_id", "faculty_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("exam_slots.id", ondelete="CASCADE"), index=True)
    faculty_id: Mapped[int] = mapped_column(ForeignKey("faculty.id"), index=True)
    role: Mapped[str] = mapped_column(String(60), default="Invigilator")
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(10), default="auto")
    approved: Mapped[bool] = mapped_column(Boolean, default=False)


class DutyHistory(Base):
    __tablename__ = "allocation_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    faculty_id: Mapped[int] = mapped_column(ForeignKey("faculty.id"), index=True)
    exam_name: Mapped[str] = mapped_column(String(150))
    date: Mapped[dt.date] = mapped_column(Date)
    session: Mapped[str] = mapped_column(String(40))
    role: Mapped[str] = mapped_column(String(60))
    import_batch: Mapped[str] = mapped_column(String(64), default="", index=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(DateTime, server_default=func.now())
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(60))
    detail: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
