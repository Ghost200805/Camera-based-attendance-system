import os
import json
import secrets
import sqlite3
import datetime
import traceback
from http.cookies import SimpleCookie
from urllib.parse import urlparse, parse_qs, unquote
from http.server import BaseHTTPRequestHandler
from db import get_db
from services import crud
from services.monitor_service import status as monitor_status
from services.camera_service import get_frame, capture_frame, is_valid_source
from services.vision_service import encode_jpeg, encode_image_b64
from services.validation import require, now_text
from services.attendance_service import (handle_login, handle_start_class, handle_complete_class, handle_register_student,
                                         build_class_report, build_student_portal_data,
                                         build_student_records,
                                         get_current_day_and_time, mark_attendance)

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CAPTURE_DIR = os.path.join(PROJECT_ROOT, "static", "captured")
TEMPLATE_PATH = os.path.join(PROJECT_ROOT, "templates", "index.html")
MAX_BODY = 15 * 1024 * 1024
SESSIONS = {}  # token -> user_id (cleared when the server restarts)
# Friendly REST paths and the table + key column behind them
RESOURCES = {"users": "user_id", "cameras": "camera_id", "timetable": "class_id",
             "attendance": "attendance_id", "review": "review_id"}


class Denied(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class AttendanceHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send(self, code, body, ctype, headers=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, payload, headers=()):
        self._send(code, json.dumps(payload).encode("utf-8"), "application/json", headers)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length < 0 or length > MAX_BODY:
            raise ValueError("Request is too large.")
        if not length:
            return {}
        data = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("A JSON object is required.")
        return data

    def _token(self):
        morsel = SimpleCookie(self.headers.get("Cookie", "")).get("session")
        return morsel.value if morsel else ""

    def _user(self, *roles):
        uid = SESSIONS.get(self._token())
        row = None
        if uid:
            conn = get_db()
            row = conn.execute("SELECT user_id, role, department, div_code FROM users WHERE user_id=?", (uid,)).fetchone()
            conn.close()
        if not row:
            raise Denied(401, "Please sign in again.")
        if roles and row["role"] not in roles:
            raise Denied(403, "Your account is not allowed to do that.")
        return dict(row)

    def _handle(self, fn):
        try:
            parsed = urlparse(self.path)
            parts = [unquote(p) for p in parsed.path.split("/") if p]
            qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            fn(parsed.path, parts, qs)
        except Denied as e:
            self._json(e.code, {"status": "error", "message": str(e)})
        except LookupError as e:
            self._json(404, {"status": "error", "message": str(e)})
        except sqlite3.IntegrityError as e:
            self._json(400, {"status": "error", "message": f"Database rule failed: {e}"})
        except ValueError as e:
            self._json(400, {"status": "error", "message": str(e)})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception:
            traceback.print_exc()
            self._json(500, {"status": "error", "message": "Server error. See the terminal for details."})

    def do_GET(self):
        self._handle(self._get)

    def do_POST(self):
        self._handle(self._post)

    def do_PUT(self):
        self._handle(self._put)

    def do_DELETE(self):
        self._handle(self._delete)

    def _rows(self, sql, args=()):
        conn = get_db()
        try:
            return [dict(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()

    def _with_cameras(self, rows):
        for r in rows:
            r["assigned_cameras"] = [c["camera_id"] for c in self._rows(
                "SELECT camera_id FROM class_cameras WHERE class_id=? ORDER BY camera_id", (r["class_id"],))]
        return rows

    def _get(self, path, parts, qs):
        if path == "/":
            with open(TEMPLATE_PATH, "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if path.startswith("/static/captured/"):
            self._user("admin")  # STAFF DISABLED, was: ("admin", "teacher")
            fpath = os.path.join(CAPTURE_DIR, os.path.basename(path))
            if not os.path.isfile(fpath):
                raise LookupError("Image not found.")
            with open(fpath, "rb") as f:
                return self._send(200, f.read(), "image/jpeg")

        if len(parts) == 4 and parts[:2] == ["api", "cameras"] and parts[3] == "frame":
            self._user("admin")
            cam = self._rows("SELECT source, enabled FROM cameras WHERE camera_id=?", (parts[2],))
            if not cam or not cam[0]["enabled"]:
                return self._json(503, {"state": "disabled" if cam else "offline", "message": "No camera detected"})
            return self._frame(cam[0]["source"])
        if path == "/api/preview_frame":
            self._user("admin")
            source = qs.get("source", "").strip()
            if not is_valid_source(source):
                raise ValueError("Enter a device number (0, 1, ...) or an rtsp:// URL.")
            return self._frame(source)
        if path == "/api/snapshot":
            self._user("admin")
            frame, err = capture_frame(qs.get("source", ""))
            if err:
                raise ValueError(err)
            return self._json(200, {"status": "ok", "image": encode_image_b64(frame)})
        if len(parts) in (2, 3) and parts[:2] == ["api", "tables"]:
            self._user("admin")
            return self._json(200, crud.list_rows(parts[2]) if len(parts) == 3 else list(crud.TABLES))

        if path == "/api/active_classes":
            self._user("admin")
            course, div = qs.get("course") or "MCA", qs.get("division") or "DIV-A"
            day, time_ = get_current_day_and_time(qs.get("day", ""), qs.get("time", ""))
            rows = [r for r in self._rows("SELECT * FROM timetable ORDER BY course_code, div_code, start_time")
                    if course in ("ALL", r["course_code"]) and div in ("ALL", r["div_code"])]
            now = {r["class_id"] for r in rows
                   if day in [d.strip() for d in r["days"].split(",")] and r["start_time"] <= time_ < r["end_time"]}
            # A class started today stays listed until completed, even past its end time.
            running = {r["class_id"] for r in self._rows(
                "SELECT class_id FROM sessions WHERE status='ACTIVE' AND date=?", (datetime.date.today().isoformat(),))}
            rows = [r for r in rows if r["class_id"] in now or r["class_id"] in running]
            rows.sort(key=lambda r: r["class_id"] not in now)
            return self._json(200, {"day": day, "time": time_, "exact_time_match": bool(now),
                                    "classes": self._with_cameras(rows)})
        if path == "/api/users":
            self._user("admin")
            return self._json(200, self._rows("SELECT u.user_id, u.username, u.name, u.role, u.department, u.div_code, u.has_face, u.photo_path, u.created_at, a.access_level, t.designation FROM users u LEFT JOIN admins a ON u.user_id=a.user_id LEFT JOIN teachers t ON u.user_id=t.user_id ORDER BY u.role, u.user_id"))
        if path == "/api/cameras":
            self._user("admin")
            return self._json(200, self._rows("SELECT * FROM cameras ORDER BY camera_id"))
        if path == "/api/timetable":
            self._user("admin")
            return self._json(200, self._with_cameras(self._rows("SELECT t.*, u.name AS teacher_name FROM timetable t LEFT JOIN users u ON t.teacher_user_id=u.user_id ORDER BY t.course_code, t.div_code, t.start_time")))
        listings = {
            "/api/enrollment": "SELECT e.*, u.name AS student_name, t.name AS class_name FROM enrollment e JOIN users u ON e.student_user_id=u.user_id JOIN timetable t ON e.class_id=t.class_id ORDER BY e.class_id, e.student_user_id",
            "/api/sessions": "SELECT * FROM sessions ORDER BY started_at DESC",
            "/api/attendance": "SELECT a.*, u.name AS student_name, u.username, t.course_code, t.div_code FROM attendance a JOIN users u ON a.student_user_id=u.user_id JOIN timetable t ON a.class_id=t.class_id ORDER BY a.date DESC, a.marked_at DESC",
            "/api/review": "SELECT review_id, camera_id, class_id, suggested_user_id, resolved_user_id, detected_name, reason, date, timestamp, score, snapshot_path, status, resolved_at FROM review_queue ORDER BY timestamp DESC",
            "/api/locations": "SELECT l.*, u.name, u.role FROM locations l JOIN users u ON l.user_id=u.user_id ORDER BY l.timestamp DESC",
        }
        if path in listings:
            self._user("admin")  # STAFF DISABLED, was: ("admin", "teacher")
            return self._json(200, self._rows(listings[path]))
        if path == "/api/student_portal":
            user = self._user()
            if user["role"] != "student":
                return self._json(200, build_student_portal_data(qs.get("course", "ALL"), qs.get("division", "ALL"), qs.get("student_id", "ALL")))
            # A student always gets their own course, division and records; the query string is ignored.
            data = build_student_portal_data(user["department"], user["div_code"], user["user_id"])
            return self._json(200, {"course": user["department"], "division": user["div_code"], "slots": data["slots"],
                                    "records": build_student_records(user["user_id"])})
        if len(parts) == 3 and parts[:2] == ["api", "class_report"]:
            self._user("admin")  # STAFF DISABLED, was: ("admin", "teacher")
            report = build_class_report(parts[2], qs.get("date") or datetime.date.today().isoformat())
            report["monitor"] = monitor_status.get((report["session"] or {}).get("session_id"))
            return self._json(200, report)
        raise LookupError("Not found.")

    def _frame(self, source):
        frame, state = get_frame(source, wait=1.0)
        if frame is None:
            return self._json(503, {"state": state, "message": "No camera detected"})
        h, w = frame.shape[:2]
        if w > 960:
            import cv2
            frame = cv2.resize(frame, (960, int(h * 960 / w)))
        self._send(200, encode_jpeg(frame, 75), "image/jpeg")

    def _post(self, path, parts, qs):
        data = self._body()
        if path == "/api/login":
            code, out = handle_login(data)
            headers = []
            if code == 200:
                token = secrets.token_urlsafe(32)
                SESSIONS[token] = out["user"]["user_id"]
                headers.append(("Set-Cookie", f"session={token}; HttpOnly; SameSite=Strict; Path=/"))
            return self._json(code, out, headers)
        if path == "/api/logout":
            SESSIONS.pop(self._token(), None)
            return self._json(200, {"status": "ok"}, [("Set-Cookie", "session=; Max-Age=0; Path=/")])
        actions = {"/api/start_class": handle_start_class, "/api/complete_class": handle_complete_class,
                   "/api/register_student": handle_register_student}
        if path in actions:
            self._user("admin")
            return self._json(*actions[path](data))
        if path == "/api/attendance":
            self._user("admin")  # STAFF DISABLED, was: ("admin", "teacher")
            uid, cid = require(data, "student_user_id"), require(data, "class_id")
            status = require(data, "status").upper()
            if status not in ("PRESENT", "ABSENT", "UNMARKED"):
                raise ValueError("Status must be PRESENT, ABSENT or UNMARKED.")
            date = data.get("date") or datetime.date.today().isoformat()
            conn = get_db()
            try:
                if not conn.execute("SELECT 1 FROM enrollment WHERE class_id=? AND student_user_id=?", (cid, uid)).fetchone():
                    raise ValueError("Student is not enrolled in this class.")
                ses = conn.execute("SELECT session_id FROM sessions WHERE class_id=? AND date=? ORDER BY started_at DESC LIMIT 1", (cid, date)).fetchone()
                att_id = mark_attendance(conn, uid, cid, date, status, "manual", session_id=ses["session_id"] if ses else None)
                conn.commit()
            finally:
                conn.close()
            return self._json(200, {"status": "ok", "attendance_id": att_id})

        self._user("admin")
        if len(parts) == 3 and parts[:2] == ["api", "tables"]:
            return self._json(200, {"status": "ok", "key": crud.create_row(parts[2], data.get("values"))})
        if path == "/api/assign_class_camera":
            crud_values = {"class_id": require(data, "class_id"), "camera_id": require(data, "camera_id")}
            conn = get_db()
            try:
                conn.execute("INSERT OR IGNORE INTO class_cameras (class_id, camera_id, assigned_at) VALUES (?,?,?)", (*crud_values.values(), now_text()))
                conn.commit()
            finally:
                conn.close()
            return self._json(200, {"status": "ok"})
        if path in ("/api/users", "/api/cameras", "/api/timetable", "/api/enrollment"):
            table = parts[1]
            values = dict(data)
            if table == "users":
                values.setdefault("role", "student")
                values.setdefault("password", "pass123")
                values.pop("access_level", None)
                values.pop("designation", None)
                if values["role"] != "student":
                    values["div_code"] = None
            if table == "cameras":
                values.setdefault("type", "webcam")
            return self._json(200, {"status": "ok", **crud.create_row(table, values)})
        raise LookupError("Not found.")

    def _put(self, path, parts, qs):
        data = self._body()
        if len(parts) == 3 and parts[:2] == ["api", "attendance"]:
            self._user("admin")  # STAFF DISABLED, was: ("admin", "teacher")
            status = str(data.get("status", "PRESENT")).upper()
            crud.update_row("attendance", {"attendance_id": parts[2]},
                            {"status": status, "method": "manual_edit", "marked_at": now_text()})
            return self._json(200, {"status": "ok", "attendance_id": parts[2], "new_status": status})
        self._user("admin")
        if len(parts) == 3 and parts[:2] == ["api", "tables"]:
            crud.update_row(parts[2], data.get("key"), data.get("values"))
            return self._json(200, {"status": "ok"})
        if len(parts) == 3 and parts[0] == "api" and parts[1] in RESOURCES:
            table = "review_queue" if parts[1] == "review" else parts[1]
            values = dict(data)
            if table == "review_queue":
                values.setdefault("status", "RESOLVED")
                values["resolved_at"] = now_text()
            crud.update_row(table, {RESOURCES[parts[1]]: parts[2]}, values)
            return self._json(200, {"status": "ok", RESOURCES[parts[1]]: parts[2]})
        raise LookupError("Not found.")

    def _delete(self, path, parts, qs):
        data = self._body()
        if len(parts) == 3 and parts[:2] == ["api", "attendance"]:
            self._user("admin")  # STAFF DISABLED, was: ("admin", "teacher")
            crud.delete_row("attendance", {"attendance_id": parts[2]})
            return self._json(200, {"status": "ok"})
        user = self._user("admin")
        if len(parts) == 3 and parts[:2] == ["api", "tables"]:
            table, key = parts[2], data.get("key") or {}
        elif len(parts) == 3 and parts[0] == "api" and parts[1] in RESOURCES:
            table = "review_queue" if parts[1] == "review" else parts[1]
            key = {RESOURCES[parts[1]]: parts[2]}
        elif len(parts) == 4 and parts[:2] in (["api", "enrollment"], ["api", "class_cameras"]):
            table = parts[1]
            key = {"class_id": parts[2], ("student_user_id" if table == "enrollment" else "camera_id"): parts[3]}
        else:
            raise LookupError("Not found.")
        if table == "users" and key.get("user_id") == user["user_id"]:
            raise ValueError("You cannot delete the account you are signed in with.")
        crud.delete_row(table, key)
        self._json(200, {"status": "ok"})
