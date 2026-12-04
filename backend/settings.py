"""Backend settings, read once from the environment (and the project `.env`)."""

from __future__ import annotations

import os
from pathlib import Path

import config  # noqa: F401  -- importing it loads the project's .env

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# PostgreSQL is the target database. The default points at the instance
# defined in docker-compose.yml. Any SQLAlchemy URL works, which is how the
# test suite (and a machine without PostgreSQL) runs on SQLite instead.
DATABASE_URL: str = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://recruitai:recruitai@localhost:5432/recruitai"
).strip()

# Where uploaded resumes are kept. They are personal data: the directory is
# gitignored and files are named by content hash, never by the candidate.
STORAGE_DIR: Path = Path(os.environ.get("STORAGE_DIR", "") or PROJECT_ROOT / "storage" / "resumes")

# Encrypts stored resumes and backups when set (see backend/storage.py). Create one with
# `python -m backend.storage --new-key`. Without it, files are stored as uploaded.
DATA_ENCRYPTION_KEY: str = os.environ.get("DATA_ENCRYPTION_KEY", "").strip()

# The application's own log (errors and events, never personal data). Rotated at 1 MB, five kept.
LOG_DIR: Path = Path(os.environ.get("LOG_DIR", "") or PROJECT_ROOT / "logs")

# Backups (`python -m backend.backup`): where they go and how many are kept.
BACKUP_DIR: Path = Path(os.environ.get("BACKUP_DIR", "") or PROJECT_ROOT / "backups")
BACKUP_KEEP: int = int(os.environ.get("BACKUP_KEEP", "14") or 14)
# The folder holding pg_dump, when it is not on PATH (e.g. C:\Program Files\PostgreSQL\16\bin).
PG_BIN: str = os.environ.get("PG_BIN", "").strip()

# The State whose SET/SLET is valid for appointment here (cl. 3.3, p. 58).
INSTITUTION_STATE: str = os.environ.get("INSTITUTION_STATE", "Maharashtra").strip()

# Named in candidate emails.
INSTITUTION_NAME: str = os.environ.get("INSTITUTION_NAME", "MIT-ADT University, Pune").strip()

# Outgoing mail (Gate 3). With no SMTP_HOST nothing can be sent: an approved email waits.
SMTP_HOST: str = os.environ.get("SMTP_HOST", "").strip()
SMTP_PORT: int = int(os.environ.get("SMTP_PORT", "587") or 587)
SMTP_USER: str = os.environ.get("SMTP_USER", "").strip()
SMTP_PASSWORD: str = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM: str = os.environ.get("SMTP_FROM", "").strip()
SMTP_STARTTLS: bool = os.environ.get("SMTP_STARTTLS", "true").strip().lower() not in ("0", "false", "no")
# A development safeguard: when set, every email goes to this address and never to a candidate.
EMAIL_REDIRECT_TO: str = os.environ.get("EMAIL_REDIRECT_TO", "").strip()

# Whether an applicant is sent an acknowledgement of receipt. Set to "false" to turn it off.
ACKNOWLEDGE_APPLICATIONS: bool = os.environ.get("ACKNOWLEDGE_APPLICATIONS", "true").strip().lower() not in ("0", "false", "no")

# The address people reach this application at, used in links that are emailed (a password reset).
# Empty means the address of the request that asked for the link, which is right on one computer.
PUBLIC_BASE_URL: str = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")

# The address the app runs at on this computer, for a letter written with no page open (an acknowledgement, an
# invitation, an offer) while PUBLIC_BASE_URL is empty, so a candidate's letter always carries their link
# (asked in testing, 2026-12-04).
LOCAL_BASE_URL: str = os.environ.get("LOCAL_BASE_URL", "http://127.0.0.1:8000").strip().rstrip("/")

# The privacy notice on the application form: whom to write to about one's data, and how long it is kept. Both are
# the university's to state; until they are set, the notice says HR and the university's record-keeping rules.
PRIVACY_CONTACT: str = os.environ.get("PRIVACY_CONTACT", "").strip()
DATA_RETENTION: str = os.environ.get("DATA_RETENTION", "").strip()

# Incoming mail (the inbox channel). Read over IMAP, read-only, and only when a person asks.
# The login defaults to the sending account, since one mailbox often does both.
IMAP_HOST: str = os.environ.get("IMAP_HOST", "").strip()
IMAP_PORT: int = int(os.environ.get("IMAP_PORT", "993") or 993)
IMAP_USER: str = (os.environ.get("IMAP_USER", "") or SMTP_USER).strip()
IMAP_PASSWORD: str = os.environ.get("IMAP_PASSWORD", "") or SMTP_PASSWORD
IMAP_FOLDER: str = os.environ.get("IMAP_FOLDER", "INBOX").strip()
# Addresses a Google Form response may come from (comma-separated). Empty means the mailbox's own address.
GOOGLE_FORM_SENDERS: str = os.environ.get("GOOGLE_FORM_SENDERS", "").strip()
