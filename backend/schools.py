"""Schools and their departments, kept by the university administrator.

A school or department is never deleted: openings, applications and grants
point at it. Closing one hides it from new openings and criteria and closes
its open openings; its records stay and can still be read. It is still
offered for access grants, marked closed, so someone can be given access to
those records. It can be opened again.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import Department, JobOpening, Regulator, School

_ID_RE = re.compile(r"^SCH-(\d+)$")


class SchoolError(Exception):
    """The change cannot be made. The message is for the person."""


def _tidy(text: str | None, limit: int) -> str:
    return " ".join((text or "").split())[:limit]


def regulators(session: Session) -> list[Regulator]:
    return list(session.scalars(select(Regulator).order_by(Regulator.regulator_id)))


def _check(session: Session, name: str, faculty: str, regulator_id: str, overlay_id: str | None,
           school_id: str | None = None) -> None:
    if not name:
        raise SchoolError("Enter the school's name.")
    if not faculty:
        raise SchoolError("Enter the faculty the school belongs to.")
    same = session.scalar(select(School).where(func.lower(School.name) == name.lower()))
    if same is not None and same.school_id != school_id:
        raise SchoolError(f"There is already a school called {same.name}.")
    known = {r.regulator_id for r in regulators(session)}
    if regulator_id not in known:
        raise SchoolError("Choose the regulator from the list.")
    if overlay_id and (overlay_id not in known or overlay_id == regulator_id):
        raise SchoolError("Choose a second regulator from the list, different from the first, or none.")


def next_school_id(session: Session) -> str:
    numbers = [int(m.group(1)) for m in (_ID_RE.match(s) for s in session.scalars(select(School.school_id))) if m]
    return f"SCH-{max(numbers, default=0) + 1:03d}"


def add_school(session: Session, *, name: str, faculty: str, regulator_id: str, overlay_regulator_id: str = "") -> School:
    name, faculty = _tidy(name, 200), _tidy(faculty, 120)
    _check(session, name, faculty, regulator_id, overlay_regulator_id or None)
    school = School(school_id=next_school_id(session), name=name, faculty=faculty, regulator_id=regulator_id,
                    overlay_regulator_id=overlay_regulator_id or None, is_hiring_unit=True, login_required=True)
    session.add(school)
    session.flush()
    return school


def update_school(session: Session, school: School, *, name: str, faculty: str, regulator_id: str,
                  overlay_regulator_id: str = "") -> None:
    """Correct a school's details. Openings keep their own rule set, chosen when each was created."""
    name, faculty = _tidy(name, 200), _tidy(faculty, 120)
    _check(session, name, faculty, regulator_id, overlay_regulator_id or None, school.school_id)
    school.name, school.faculty = name, faculty
    school.regulator_id, school.overlay_regulator_id = regulator_id, overlay_regulator_id or None
    session.flush()


def _close_openings(session: Session, *conditions) -> int:
    now = datetime.now(timezone.utc)
    closed = 0
    for opening in session.scalars(select(JobOpening).where(JobOpening.status == "OPEN", *conditions)):
        opening.status, opening.closed_at = "CLOSED", now
        closed += 1
    return closed


def close_school(session: Session, school: School) -> int:
    """Close a school and its openings still open. Returns how many openings it closed."""
    if school.closed_at is not None:
        return 0
    school.closed_at = datetime.now(timezone.utc)
    closed = _close_openings(session, JobOpening.school_id == school.school_id)
    session.flush()
    return closed


def reopen_school(session: Session, school: School) -> None:
    """Offer the school again. Its openings stay closed; HR reopens the ones it wants."""
    school.closed_at = None
    session.flush()


def add_department(session: Session, school: School, name: str) -> Department:
    name = _tidy(name, 200)
    if not name:
        raise SchoolError("Enter the department's name.")
    if school.closed_at is not None:
        raise SchoolError(f"{school.name} is closed. Open it again before adding a department.")
    same = _department_named(session, school.school_id, name)
    if same is not None:
        raise SchoolError(f"{school.name} already has a department called {same.name}"
                          + (" (closed: open it again instead)." if same.closed_at else "."))
    department = Department(school_id=school.school_id, name=name)
    session.add(department)
    school.has_departments = True
    session.flush()
    return department


def rename_department(session: Session, department: Department, name: str) -> None:
    name = _tidy(name, 200)
    if not name:
        raise SchoolError("Enter the department's new name.")
    same = _department_named(session, department.school_id, name)
    if same is not None and same.department_id != department.department_id:
        raise SchoolError(f"{department.school.name} already has a department called {same.name}.")
    department.name = name
    session.flush()


def close_department(session: Session, department: Department) -> int:
    """Close a department and its openings still open. Returns how many openings it closed."""
    if department.closed_at is not None:
        return 0
    department.closed_at = datetime.now(timezone.utc)
    closed = _close_openings(session, JobOpening.department_id == department.department_id)
    session.flush()
    return closed


def reopen_department(session: Session, department: Department) -> None:
    if department.school.closed_at is not None:
        raise SchoolError(f"{department.school.name} is closed. Open the school again first.")
    department.closed_at = None
    session.flush()


def _department_named(session: Session, school_id: str, name: str) -> Department | None:
    return session.scalar(select(Department).where(Department.school_id == school_id,
                                                   func.lower(Department.name) == name.lower()))


def open_schools(session: Session) -> list[School]:
    """Schools offered for something new, by name."""
    return [s for s in session.scalars(select(School).order_by(School.name)) if s.is_open]
