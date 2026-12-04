"""The merit list as the Selection Committee signs it (gap review, 2026-11-26): a page to print and an Excel file.

Built from the merit list on the Interviews page (backend.interviews.merit_list):
the rank, reference and name, category, each panel member's marks by
criterion, the average and the result.
"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from backend import interviews
from backend.models import CandidatePersonalDetails, JobOpening, User
from backend.export import _safe  # text a spreadsheet shows as typed, never runs as a formula
from backend.reporting import RANKS

_HEADER = PatternFill("solid", fgColor="EDE7F6")


def build(session: Session, opening: JobOpening) -> dict:
    """What the merit list says: its rows, the marking scheme, and the members who marked (in the order they joined)."""
    scheme = interviews.scheme_for(session, opening)
    rows, member_ids = [], [m.user_id for m in interviews.panel(session, opening.opening_id)]
    for r in interviews.merit_list(session, opening):
        a = r["a"]
        personal = session.get(CandidatePersonalDetails, a.candidate_id)
        by_member = {m.user_id: m for m in r["interview"].marks}
        member_ids += [u for u in by_member if u not in member_ids]
        rows.append({**r, "name": a.applicant_name or (personal.full_name if personal else None), "by_member": by_member})
    members = [session.get(User, u) for u in member_ids]
    return {"o": opening, "post": RANKS.get(opening.designation, opening.designation), "scheme": scheme,
            "max_total": interviews.max_total(scheme), "rows": rows, "members": members}


def workbook(data: dict) -> bytes:
    """The merit list as an Excel file: one row per candidate, a column for every member's mark on every criterion."""
    wb = Workbook()
    ws = wb.active
    ws.title = "merit_list"
    o = data["o"]
    ws.append([f"Merit list: {o.reference}, {data['post']}, {o.school.name}" + (f", {o.department.name}" if o.department else "")])
    ws.append([f"Made {datetime.now().strftime('%d-%m-%Y %H:%M')}. Out of {data['max_total']}. "
               "Equal averages share a rank; among them the earlier application is listed first."])
    ws.append([])
    columns = ["Rank", "Reference", "Name", "Category"]
    for member in data["members"]:
        columns += [f"{member.name}: {words} ({most})" for _, words, most in data["scheme"]] + [f"{member.name}: total"]
    columns += ["Average", "Result"]
    ws.append(columns)
    for r in data["rows"]:
        line = [r["rank"], r["a"].reference, r["name"], r["a"].category]
        for member in data["members"]:
            mark = r["by_member"].get(member.user_id)
            line += [mark.scores.get(key) if mark else None for key, _, _ in data["scheme"]] + [mark.total if mark else None]
        line += [r["average"], interviews.RESULTS.get(r["result"].result) if r["result"] else "Not yet"]
        ws.append([_safe(v) for v in line])
    header_row = 4
    for cell in ws[header_row]:
        cell.font, cell.fill = Font(bold=True), _HEADER
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = f"C{header_row + 1}"
    for i in range(1, len(columns) + 1):
        ws.column_dimensions[get_column_letter(i)].width = 26 if i == 3 else 14
    ws.append([])
    ws.append(["Signed by the Selection Committee"])
    for member in data["members"]:
        ws.append([member.name, "", "Signature:", "", "Date:"])
    ws.append(["Chairperson", "", "Signature:", "", "Date:"])
    out = BytesIO()
    wb.save(out)
    return out.getvalue()
