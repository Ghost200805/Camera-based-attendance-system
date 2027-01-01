import re
import datetime
from services.camera_service import is_valid_source

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def now_text() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def require(data: dict, key: str) -> str:
    value = str(data.get(key) if data.get(key) is not None else "").strip()
    if not value:
        raise ValueError(f"'{key}' is required.")
    return value


def check_id(value, label="ID") -> str:
    value = str(value or "").strip()
    if value in (".", "..") or not ID_RE.match(value):
        raise ValueError(f"{label} may use only letters, numbers, dot, dash and underscore.")
    return value


def check_date(value):
    try:
        date = datetime.date.fromisoformat(value)
        if date.isoformat() == value:
            return value
    except (TypeError, ValueError):
        pass
    raise ValueError("Use a valid date in YYYY-MM-DD format.")


def check_row(table: str, row: dict):
    """Business rules applied to a complete row before it is written."""
    for key in ("date", "created_at", "enrolled_at", "started_at", "marked_at", "timestamp"):
        if key in row:
            check_date(str(row[key]) if key == "date" else str(row[key])[:10])
    if table == "cameras":
        if not is_valid_source(row.get("source")):
            raise ValueError("Camera source must be a device number (0, 1, ...) or an rtsp:// / http:// URL.")
        if str(row.get("enabled")) not in ("0", "1"):
            raise ValueError("'enabled' must be 0 or 1.")
    if table == "timetable":
        start, end = str(row.get("start_time")), str(row.get("end_time"))
        for t in (start, end):
            if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", t):
                raise ValueError("Times must be HH:MM (24 hour).")
        if start >= end:
            raise ValueError("Start time must be before end time.")
        days = [d.strip() for d in str(row.get("days") or "").split(",")]
        if not all(d in DAYS for d in days):
            raise ValueError("Days must be like Mon or Mon,Wed.")
    if table == "attendance" and row.get("status") not in ("PRESENT", "ABSENT", "UNMARKED"):
        raise ValueError("Status must be PRESENT, ABSENT or UNMARKED.")
