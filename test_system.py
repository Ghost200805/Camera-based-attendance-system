"""End-to-end tests. Uses a temporary database and temporary images: your data is not touched.
Run: python test_system.py
"""
import os
import json
import time
import base64
import datetime
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

TMP = tempfile.mkdtemp()
os.environ["ATTENDANCE_DB"] = os.path.join(TMP, "test.db")

import numpy as np
import cv2
from db import init_db, get_db, hash_password
from routes import AttendanceHandler
import routes.api_router as router
import services.attendance_service as att
import services.camera_service as cams
import services.monitor_service as monitor

router.CAPTURE_DIR = att.CAPTURE_DIR = TMP


class FakeCamera(BaseHTTPRequestHandler):
    """A network camera: serves MJPEG, so the real OpenCV capture path is exercised."""
    pictures = {}
    running = True

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.end_headers()
        try:
            while FakeCamera.running:
                jpg = cv2.imencode(".jpg", self.pictures[self.path])[1].tobytes()
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n%s\r\n" % (len(jpg), jpg))
                time.sleep(0.05)
        except OSError:
            pass


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


class Client:
    def __init__(self, base, user=None, password=None):
        self.base, self.cookie = base, ""
        if user:
            code, _ = self("POST", "/api/login", {"username": user, "password": password})
            assert code == 200, f"login failed for {user}"

    def __call__(self, method, path, body=None):
        req = urllib.request.Request(self.base + path, method=method, headers={"Cookie": self.cookie},
                                     data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                self.cookie = (r.headers.get("Set-Cookie") or self.cookie).split(";")[0]
                data = r.read()
                return r.status, json.loads(data) if r.headers["Content-Type"] == "application/json" else data
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())


def sample_faces():
    """Two different real people, if the optional sample packages are installed."""
    try:
        import skimage.data
        import matplotlib.cbook
        a = cv2.cvtColor(skimage.data.astronaut(), cv2.COLOR_RGB2BGR)
        b = cv2.imread(str(matplotlib.cbook.get_sample_data("grace_hopper.jpg", asfileobj=False)))
        return a, b
    except Exception:
        return None


def b64(img):
    return "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", img)[1]).decode()


class SystemTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.app, base = serve(AttendanceHandler)
        cls.camsrv, cls.camurl = serve(FakeCamera)
        blank = np.full((480, 640, 3), 90, np.uint8)
        FakeCamera.pictures = {"/one": blank, "/two": blank.copy()}
        cls.base = base
        cls.admin = Client(base, "admin", "admin123")

    @classmethod
    def tearDownClass(cls):
        FakeCamera.running = False
        cls.app.shutdown()
        cls.camsrv.shutdown()

    def ok(self, method, path, body=None, client=None):
        code, out = (client or self.admin)(method, path, body)
        self.assertEqual(code, 200, f"{method} {path}: {out}")
        return out

    def new_class(self, cid):
        self.ok("POST", "/api/timetable", {"class_id": cid, "course_code": "MCA", "course_name": "T", "div_code": "DIV-A",
                                           "days": "Sun", "start_time": "20:00", "end_time": "21:00"})

    def frame(self, cam, tries=60):
        for _ in range(tries):
            code, out = self.admin("GET", f"/api/cameras/{cam}/frame")
            if code == 200 or out.get("state") != "connecting":
                break
            time.sleep(0.2)
        return code, out

    def test_1_access_control(self):
        anon = Client(self.base)
        for path in ("/api/users", "/api/cameras", "/api/tables/users", "/api/student_portal", "/static/captured/x.jpg"):
            self.assertEqual(anon("GET", path)[0], 401, path)
        self.assertEqual(anon("DELETE", "/api/users/USR-TCH-1")[0], 401)
        self.assertEqual(anon("POST", "/api/login", {"username": "admin", "password": "no"})[0], 401)
        # staff sign-in is disabled, even with the password of an existing database
        conn = get_db()
        conn.execute("UPDATE users SET password_hash=? WHERE user_id='USR-TCH-1'", (hash_password("teacher123"),))
        conn.commit()
        conn.close()
        self.assertEqual(anon("POST", "/api/login", {"username": "prof.mehta", "password": "teacher123"})[0], 401)
        self.ok("POST", "/api/users", {"user_id": "ST1", "username": "st1", "name": "S", "password": "p", "department": "MBA", "div_code": "DIV-B"})
        student = Client(self.base, "st1", "p")
        for path in ("/api/timetable", "/api/tables/users", "/api/attendance"):
            self.assertEqual(student("GET", path)[0], 403, path)
        portal = student("GET", "/api/student_portal?course=MCA&division=DIV-A&student_id=ALL")[1]
        self.assertEqual({(x["course_code"], x["div_code"]) for x in portal["slots"]}, {("MBA", "DIV-B")})
        self.assertNotIn("students", portal)
        self.ok("DELETE", "/api/users/ST1")
        self.assertEqual(self.admin("DELETE", "/api/users/USR-ADMIN-1")[0], 400)

    def test_2_live_cameras(self):
        self.new_class("CAMTEST")
        code, out = self.admin("POST", "/api/start_class", {"class_id": "CAMTEST"})
        self.assertEqual(code, 400)
        self.assertIn("No camera detected", out["message"])
        for cam, src in (("T1", self.camurl + "/one"), ("T2", self.camurl + "/two"), ("TDEAD", "http://127.0.0.1:1/x"), ("TUSB", "63")):
            self.ok("POST", "/api/cameras", {"camera_id": cam, "name": cam, "source": src})
            self.ok("POST", "/api/assign_class_camera", {"class_id": "CAMTEST", "camera_id": cam})
        self.ok("POST", "/api/start_class", {"class_id": "CAMTEST"})
        self.assertEqual(len(self.ok("GET", "/api/class_report/CAMTEST")["assigned_cameras"]), 4)
        for cam in ("T1", "T2"):
            code, jpg = self.frame(cam)
            self.assertEqual(code, 200, jpg)
            self.assertEqual(jpg[:2], b"\xff\xd8")
        for cam in ("TDEAD", "TUSB"):
            code, out = self.frame(cam)
            self.assertEqual((code, out["message"]), (503, "No camera detected"))
        self.ok("PUT", "/api/cameras/T2", {"enabled": 0})
        self.assertEqual(self.admin("GET", "/api/cameras/T2/frame")[1]["state"], "disabled")
        self.assertEqual(self.admin("GET", "/api/preview_frame?source=/etc/passwd")[0], 400)
        self.ok("POST", "/api/complete_class", {"class_id": "CAMTEST"})
        self.assertEqual(self.admin("POST", "/api/complete_class", {"class_id": "CAMTEST"})[0], 404)

    def test_3_crud_every_table(self):
        t = "/api/tables/"
        rows = lambda name: self.ok("GET", t + name)["rows"]
        make = lambda name, values: self.ok("POST", t + name, {"values": values})
        edit = lambda name, key, values: self.ok("PUT", t + name, {"key": key, "values": values})
        drop = lambda name, key: self.ok("DELETE", t + name, {"key": key})

        make("users", {"user_id": "CU1", "username": "cu1", "name": "O'Brien", "role": "student", "password": "p", "department": "MCA", "div_code": "DIV-A"})
        self.assertNotIn("password_hash", rows("users")[0])
        self.assertTrue(any(r["student_user_id"] == "CU1" for r in rows("enrollment")))
        Client(self.base, "cu1", "p")
        make("users", {"user_id": "CA1", "username": "ca1", "name": "A", "role": "admin", "password": "p"})
        self.assertTrue(any(r["user_id"] == "CA1" for r in rows("admins")))
        edit("users", {"user_id": "CA1"}, {"role": "teacher"})
        self.assertTrue(any(r["user_id"] == "CA1" for r in rows("teachers")))
        self.assertFalse(any(r["user_id"] == "CA1" for r in rows("admins")))
        make("cameras", {"camera_id": "CC1", "name": "c", "source": "0", "type": "webcam"})
        make("timetable", {"class_id": "CK1", "course_code": "MCA", "course_name": "n", "div_code": "DIV-A", "days": "Mon", "start_time": "18:00", "end_time": "19:00"})

        cases = [
            ("admins", {"admin_id": "AX", "user_id": "CU1"}, {"admin_id": "AX"}, {"access_level": "ADMIN"}),
            ("teachers", {"teacher_id": "TX", "user_id": "CU1"}, {"teacher_id": "TX"}, {"designation": "Dr"}),
            ("class_cameras", {"class_id": "CK1", "camera_id": "CC1"}, {"class_id": "CK1", "camera_id": "CC1"}, {"assigned_at": "2026-01-01 00:00:00"}),
            ("enrollment", {"class_id": "CK1", "student_user_id": "CU1"}, {"class_id": "CK1", "student_user_id": "CU1"}, {"enrolled_at": "2026-01-01 00:00:00"}),
            ("sessions", {"session_id": "S1", "class_id": "CK1", "camera_id": "CC1", "date": "2026-01-01"}, {"session_id": "S1"}, {"status": "COMPLETED"}),
            ("attendance", {"attendance_id": "A1", "student_user_id": "CU1", "class_id": "CK1", "date": "2026-01-01", "status": "PRESENT", "method": "manual"}, {"attendance_id": "A1"}, {"status": "ABSENT"}),
            ("review_queue", {"review_id": "R1", "camera_id": "CC1", "class_id": "CK1", "reason": "x", "date": "2026-01-01"}, {"review_id": "R1"}, {"status": "RESOLVED"}),
            ("locations", {"user_id": "CU1", "last_camera_id": "CC1", "camera_name": "c"}, {"user_id": "CU1"}, {"camera_name": "d"}),
            ("cameras", {"camera_id": "CC2", "name": "c", "source": "1", "type": "webcam"}, {"camera_id": "CC2"}, {"name": "z"}),
            ("timetable", {"class_id": "CK2", "course_code": "MBA", "course_name": "n", "div_code": "DIV-B", "days": "Tue", "start_time": "18:00", "end_time": "19:00"}, {"class_id": "CK2"}, {"course_name": "m"}),
            ("users", {"user_id": "CU2", "username": "cu2", "name": "B", "role": "student", "password": "p"}, {"user_id": "CU2"}, {"name": "C"}),
        ]
        for name, values, key, change in cases:
            with self.subTest(table=name):
                match = lambda: [r for r in rows(name) if all(r[k] == v for k, v in key.items())]
                make(name, values)
                self.assertEqual(len(match()), 1)
                edit(name, key, change)
                for col, value in change.items():
                    self.assertEqual(match()[0][col], value)
                drop(name, key)
                self.assertEqual(match(), [])

        self.assertEqual(self.admin("GET", t + "sqlite_master")[0], 404)
        self.assertEqual(self.admin("POST", t + "cameras", {"values": {"camera_id": "bad id", "name": "n", "source": "0", "type": "w"}})[0], 400)
        self.assertEqual(self.admin("POST", t + "cameras", {"values": {"camera_id": "B", "name": "n", "source": "C:/x.mp4", "type": "w"}})[0], 400)
        self.assertEqual(self.admin("PUT", t + "timetable", {"key": {"class_id": "CK1"}, "values": {"start_time": "12:45"}})[0], 400)
        self.assertEqual(self.admin("PUT", t + "users", {"key": {"user_id": "USR-ADMIN-1"}, "values": {"role": "student"}})[0], 400)
        self.assertEqual(self.admin("PUT", "/api/timetable/CK1", {"room_camera_id": "NOPE"})[0], 400)
        self.assertEqual(self.admin("POST", "/api/start_class", {})[0], 400)

    def test_4_restart_keeps_deletions(self):
        self.ok("DELETE", "/api/timetable/MCA-A-MON1")
        init_db()
        conn = get_db()
        self.assertIsNone(conn.execute("SELECT 1 FROM timetable WHERE class_id='MCA-A-MON1'").fetchone())
        conn.close()

    def test_6_student_rows_follow_the_clock(self):
        self.ok("POST", "/api/users", {"user_id": "CLK", "username": "clk", "name": "C", "password": "p", "department": "MBA", "div_code": "DIV-A"})
        conn = get_db()
        conn.execute("UPDATE users SET created_at='2026-12-07 00:00:00' WHERE user_id='CLK'")
        conn.execute("UPDATE enrollment SET enrolled_at='2026-12-07 00:00:00' WHERE student_user_id='CLK'")
        conn.commit()
        conn.close()
        at = lambda d, h, m: att.build_student_records("CLK", datetime.datetime(2026, 12, d, h, m))
        self.assertEqual(len(at(7, 8, 59)), 0)
        self.assertEqual([r["start_time"] for r in at(7, 12, 30)], ["09:00", "10:30"])
        self.assertEqual(len(at(7, 17, 30)), 4)
        self.assertEqual(len(at(8, 9, 0)), 5)
        self.assertEqual({r["status"] for r in at(8, 9, 0)}, {"UNMARKED"})
        listed = lambda q: [c["class_id"] for c in self.ok("GET", "/api/active_classes?" + q)["classes"]
                            if c["class_id"].startswith(("MCA-", "MBA-"))]
        self.assertEqual(listed("course=MCA&division=DIV-B&day=Mon&time=11:00"), ["MCA-B-MON1"])
        self.assertEqual(listed("course=MCA&division=DIV-B&day=Mon&time=10:30"), ["MCA-B-MON1"])
        self.assertEqual(len(listed("course=ALL&division=ALL&day=Tue&time=09:30")), 4)
        self.assertEqual(listed("course=ALL&division=ALL&day=Mon&time=13:00"), [])
        self.assertEqual(listed("course=ALL&division=ALL&day=Sun&time=10:00"), [])

    def test_5_face_attendance(self):
        faces = sample_faces()
        if not faces:
            self.skipTest("pip install scikit-image matplotlib to run the face tests")
        known, stranger = faces
        self.new_class("FACE1")
        reg = self.ok("POST", "/api/register_student", {"student_id": "F1", "name": "Face One", "username": "f1", "password": "p",
                                                        "department": "MCA", "div_code": "DIV-A", "image": b64(known)})
        self.assertIn("FACE1", reg["allocated_classes"])
        conn = get_db()
        row = conn.execute("SELECT photo_path, length(face_encoding) n FROM users WHERE user_id='F1'").fetchone()
        conn.close()
        self.assertEqual((row["photo_path"], row["n"]), (None, 512))
        self.assertFalse([f for f in os.listdir(TMP) if f.startswith("reg_")])
        # one frame holding a registered student and a stranger
        a = cv2.resize(cv2.flip(known, 1), (640, 640))
        b = cv2.resize(stranger, (int(stranger.shape[1] * 640 / stranger.shape[0]), 640))
        FakeCamera.pictures["/mix"] = np.hstack([a, b])
        self.ok("POST", "/api/cameras", {"camera_id": "FC1", "name": "FC1", "source": self.camurl + "/mix"})
        self.ok("POST", "/api/assign_class_camera", {"class_id": "FACE1", "camera_id": "FC1"})

        def watch(passes=8):
            for _ in range(passes):
                monitor.check_once()
                time.sleep(0.3)

        conn = get_db()
        count = lambda: conn.execute("SELECT (SELECT COUNT(*) FROM attendance WHERE class_id='FACE1'), (SELECT COUNT(*) FROM review_queue WHERE class_id='FACE1')").fetchone()[:]
        watch(3)
        self.assertEqual(count(), (0, 0))  # nothing before Start Class
        self.ok("POST", "/api/start_class", {"class_id": "FACE1"})
        watch()
        self.assertEqual(count(), (1, 1))  # one present, stranger flagged once
        att = self.ok("GET", "/api/class_report/FACE1")["roster"]
        mine = [r for r in att if r["user_id"] == "F1"][0]
        self.assertEqual(mine["status"], "PRESENT")
        self.ok("PUT", f"/api/attendance/{mine['attendance_id']}", {"status": "ABSENT"})
        watch(4)  # a manual correction must stick
        self.assertEqual([r["status"] for r in self.ok("GET", "/api/class_report/FACE1")["roster"] if r["user_id"] == "F1"], ["ABSENT"])
        self.ok("PUT", f"/api/attendance/{mine['attendance_id']}", {"status": "PRESENT"})
        self.ok("POST", "/api/complete_class", {"class_id": "FACE1"})
        conn.close()
        report = self.ok("GET", "/api/class_report/FACE1")
        self.assertEqual(report["session"]["present"], 1)
        records = [a for a in self.ok("GET", "/api/attendance") if a["class_id"] == "FACE1"]
        self.assertEqual([a["status"] for a in records], ["PRESENT"])
        student = Client(self.base, "f1", "p")
        portal = self.ok("GET", "/api/student_portal?student_id=ALL", client=student)
        mine = [r for r in portal["records"] if r["class_id"] == "FACE1"]
        self.assertEqual([r["status"] for r in mine], ["PRESENT"])
        self.assertEqual(student("GET", "/api/attendance")[0], 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
