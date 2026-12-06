"""Create / read / update / delete for every table. The schema itself is never changed."""
from db import get_db, hash_password
from services.validation import check_id, check_row, now_text

TABLES = ("users", "admins", "teachers", "cameras", "timetable", "class_cameras",
          "enrollment", "sessions", "attendance", "review_queue", "locations")
HIDDEN = {"users": {"password_hash", "face_encoding"}, "review_queue": {"image_base64_crop"}}
AUTO_TIME = ("created_at", "enrolled_at", "assigned_at", "started_at", "marked_at", "timestamp")


def _columns(conn, table):
    if table not in TABLES:
        raise LookupError("Unknown table.")
    return conn.execute(f"PRAGMA table_info({table})").fetchall()


def _keys(columns):
    return [c["name"] for c in sorted(columns, key=lambda c: c["pk"]) if c["pk"]]


def _where(keys, key):
    if not isinstance(key, dict) or any(key.get(k) in (None, "") for k in keys):
        raise ValueError(f"Key required: {', '.join(keys)}")
    return " AND ".join(f"{k}=?" for k in keys), [key[k] for k in keys]


def _clean(table, columns, values):
    allowed = {c["name"] for c in columns} - HIDDEN.get(table, set())
    values = dict(values or {})
    password = str(values.pop("password", "") or "").strip() if table == "users" else ""
    bad = set(values) - allowed
    if bad:
        raise ValueError(f"Unknown or protected column: {', '.join(sorted(bad))}")
    values = {k: (v.strip() if isinstance(v, str) else v) for k, v in values.items()}
    values = {k: (None if v == "" else v) for k, v in values.items()}
    if password:
        values["password_hash"] = hash_password(password)
    return values


def _sync_role(conn, user_id):
    role = conn.execute("SELECT role FROM users WHERE user_id=?", (user_id,)).fetchone()["role"]
    if role != "admin":
        conn.execute("DELETE FROM admins WHERE user_id=?", (user_id,))
    if role != "teacher":
        conn.execute("DELETE FROM teachers WHERE user_id=?", (user_id,))
    if role == "admin":
        conn.execute("INSERT OR IGNORE INTO admins (admin_id, user_id, access_level, created_at) VALUES (?,?,'ADMIN',?)",
                     (f"ADM-{user_id}", user_id, now_text()))
    if role == "teacher":
        conn.execute("INSERT OR IGNORE INTO teachers (teacher_id, user_id, designation, created_at) VALUES (?,?,'Faculty',?)",
                     (f"TCH-{user_id}", user_id, now_text()))


def _require_admin_left(conn):
    if not conn.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
        raise ValueError("At least one admin account must remain.")


def list_rows(table):
    conn = get_db()
    try:
        columns = _columns(conn, table)
        shown = [c["name"] for c in columns if c["name"] not in HIDDEN.get(table, set())]
        rows = [dict(r) for r in conn.execute(f"SELECT {', '.join(shown)} FROM {table}")]
        return {"table": table, "keys": _keys(columns), "columns": shown,
                "required": [c["name"] for c in columns if (c["notnull"] and c["dflt_value"] is None or c["pk"])
                             and c["name"] not in AUTO_TIME and c["name"] not in HIDDEN.get(table, set())],
                "rows": rows}
    finally:
        conn.close()


def create_row(table, values):
    conn = get_db()
    try:
        columns = _columns(conn, table)
        values = {k: v for k, v in _clean(table, columns, values).items() if v is not None}
        names = {c["name"] for c in columns}
        for col in AUTO_TIME:
            if col in names:
                values.setdefault(col, now_text())
        keys = _keys(columns)
        for k in keys:
            check_id(values.get(k), k)
        if table == "users":
            if "password_hash" not in values:
                raise ValueError("Password is required.")
        if table == "cameras":
            values.setdefault("enabled", 1)
        if table == "timetable":
            values.setdefault("name", f"{values.get('course_code')} ({values.get('div_code')}) - {values.get('course_name')}")
        check_row(table, values)
        conn.execute(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", list(values.values()))
        _after_write(conn, table, values)
        conn.commit()
        return {k: values[k] for k in keys}
    finally:
        conn.close()


def update_row(table, key, values):
    conn = get_db()
    try:
        columns = _columns(conn, table)
        keys = _keys(columns)
        values = _clean(table, columns, values)
        if any(k in values and str(values[k]) != str((key or {}).get(k)) for k in keys):
            raise ValueError("Key columns cannot be changed. Delete the row and create it again.")
        values = {k: v for k, v in values.items() if k not in keys}
        clause, args = _where(keys, key)
        old = conn.execute(f"SELECT * FROM {table} WHERE {clause}", args).fetchone()
        if not old:
            raise LookupError("Row not found.")
        if values:
            merged = {**dict(old), **values}
            if table == "timetable" and "name" not in values:
                values["name"] = merged["name"] = f"{merged['course_code']} ({merged['div_code']}) - {merged['course_name']}"
            check_row(table, merged)
            conn.execute(f"UPDATE {table} SET {', '.join(k + '=?' for k in values)} WHERE {clause}", list(values.values()) + args)
            _after_write(conn, table, merged, dict(old))
        conn.commit()
    finally:
        conn.close()


def delete_row(table, key):
    conn = get_db()
    try:
        columns = _columns(conn, table)
        clause, args = _where(_keys(columns), key)
        old = conn.execute(f"SELECT * FROM {table} WHERE {clause}", args).fetchone()
        if not old:
            raise LookupError("Row not found.")
        conn.execute(f"DELETE FROM {table} WHERE {clause}", args)
        if table == "users":
            _require_admin_left(conn)
        if table == "attendance" and old["session_id"]:
            from services.attendance_service import refresh_present_count
            refresh_present_count(conn, old["session_id"])
        if table == "class_cameras":
            conn.execute("UPDATE timetable SET room_camera_id=NULL WHERE class_id=? AND room_camera_id=?", (old["class_id"], old["camera_id"]))
        conn.commit()
    finally:
        conn.close()


def _after_write(conn, table, row, old=None):
    from services.attendance_service import sync_enrollment, refresh_present_count
    if table == "users":
        _sync_role(conn, row["user_id"])
        _require_admin_left(conn)
        moved = old is None or (old["department"], old["div_code"], old["role"]) != (row.get("department"), row.get("div_code"), row.get("role"))
        if moved:
            if old:
                conn.execute("DELETE FROM enrollment WHERE student_user_id=?", (row["user_id"],))
            if row.get("role") == "student":
                sync_enrollment(conn, row["user_id"], row.get("department", "MCA"), row.get("div_code", "DIV-A"))
    if table == "timetable" and row.get("room_camera_id"):
        conn.execute("INSERT OR IGNORE INTO class_cameras (class_id, camera_id, assigned_at) VALUES (?,?,?)",
                     (row["class_id"], row["room_camera_id"], now_text()))
    if table == "attendance" and row.get("session_id"):
        refresh_present_count(conn, row["session_id"])
