import os
import hashlib
import datetime
import sqlite3

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DB_PATH = os.path.join(PROJECT_ROOT, "attendance.db")
DB_PATH = os.environ.get("ATTENDANCE_DB", DB_PATH)
BREAK_START = "12:30"
BREAK_END = "13:30"

DEMO_TIMETABLE = [
    # --- MCA DIV-A (5 weekday + 2 Sat) ---
    ("MCA-A-MON1", "MCA", "Advanced Algorithms", "DIV-A", "Mon", "09:00", "10:30"),
    ("MCA-A-TUE1", "MCA", "Cloud & Container Security", "DIV-A", "Tue", "10:30", "12:00"),
    ("MCA-A-WED1", "MCA", "Distributed Systems", "DIV-A", "Wed", "13:30", "15:00"),
    ("MCA-A-THU1", "MCA", "Machine Learning Systems", "DIV-A", "Thu", "15:00", "16:30"),
    ("MCA-A-FRI1", "MCA", "Software Architecture", "DIV-A", "Fri", "09:00", "10:30"),
    ("MCA-A-SAT1", "MCA", "Cyber Lab Workshop I", "DIV-A", "Sat", "11:00", "12:30"),
    ("MCA-A-SAT2", "MCA", "Capstone Seminar I", "DIV-A", "Sat", "13:30", "15:00"),

    # --- MCA DIV-B (5 weekday + 2 Sat) ---
    ("MCA-B-MON1", "MCA", "Distributed Systems", "DIV-B", "Mon", "10:30", "12:00"),
    ("MCA-B-TUE1", "MCA", "Advanced Algorithms", "DIV-B", "Tue", "13:30", "15:00"),
    ("MCA-B-WED1", "MCA", "Cloud & Container Security", "DIV-B", "Wed", "09:00", "10:30"),
    ("MCA-B-THU1", "MCA", "Software Architecture", "DIV-B", "Thu", "10:30", "12:00"),
    ("MCA-B-FRI1", "MCA", "Machine Learning Systems", "DIV-B", "Fri", "15:00", "17:00"),
    ("MCA-B-SAT1", "MCA", "Cyber Lab Workshop II", "DIV-B", "Sat", "11:00", "12:30"),
    ("MCA-B-SAT2", "MCA", "Capstone Seminar II", "DIV-B", "Sat", "13:30", "15:00"),

    # --- MBA DIV-A (5 weekday + 2 Sat) ---
    ("MBA-A-MON1", "MBA", "Information Security Governance", "DIV-A", "Mon", "13:30", "15:00"),
    ("MBA-A-TUE1", "MBA", "Strategic Risk Management", "DIV-A", "Tue", "09:00", "10:30"),
    ("MBA-A-WED1", "MBA", "Enterprise IT Strategy", "DIV-A", "Wed", "10:30", "12:00"),
    ("MBA-A-THU1", "MBA", "FinTech & Compliance", "DIV-A", "Thu", "13:30", "15:00"),
    ("MBA-A-FRI1", "MBA", "Digital Transformation", "DIV-A", "Fri", "10:30", "12:00"),
    ("MBA-A-SAT1", "MBA", "Case Study Sprint A", "DIV-A", "Sat", "11:00", "12:30"),
    ("MBA-A-SAT2", "MBA", "Executive Panel A", "DIV-A", "Sat", "13:30", "15:00"),

    # --- MBA DIV-B (5 weekday + 2 Sat) ---
    ("MBA-B-MON1", "MBA", "Strategic Risk Management", "DIV-B", "Mon", "15:00", "17:00"),
    ("MBA-B-TUE1", "MBA", "Enterprise IT Strategy", "DIV-B", "Tue", "15:00", "17:00"),
    ("MBA-B-WED1", "MBA", "FinTech & Compliance", "DIV-B", "Wed", "15:00", "17:00"),
    ("MBA-B-THU1", "MBA", "Information Security Governance", "DIV-B", "Thu", "15:00", "17:00"),
    ("MBA-B-FRI1", "MBA", "Digital Transformation", "DIV-B", "Fri", "13:30", "15:00"),
    ("MBA-B-SAT1", "MBA", "Case Study Sprint B", "DIV-B", "Sat", "11:00", "12:30"),
    ("MBA-B-SAT2", "MBA", "Executive Panel B", "DIV-B", "Sat", "13:30", "15:00"),
]

# Monday-Friday: fill 09:00-17:00 (lunch 12:30-13:30). Saturday stays as listed above.
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri"]
SLOTS = [("09:00", "10:30"), ("10:30", "12:30"), ("13:30", "15:00"), ("15:00", "17:00")]


def _full_week(base):
    """Keeps each listed weekday class (same ID and subject) and fills the other slots of that day."""
    subjects = {}
    for cid, course, subject, div, day, start, end in base:
        if day in WEEKDAYS and subject not in subjects.setdefault(course, []):
            subjects[course].append(subject)
    result = []
    for cid, course, subject, div, day, start, end in base:
        if day not in WEEKDAYS:
            result.append((cid, course, subject, div, day, start, end))
            continue
        main = next(i for i, slot in enumerate(SLOTS) if slot[0] == start)
        others = [x for x in subjects[course] if x != subject]
        shift = WEEKDAYS.index(day) + (2 if div == "DIV-B" else 0)
        others = others[shift % len(others):] + others[:shift % len(others)]
        number = 1
        for i, (s_time, e_time) in enumerate(SLOTS):
            if i == main:
                result.append((cid, course, subject, div, day, s_time, e_time))
            else:
                number += 1
                result.append((cid[:-1] + str(number), course, others.pop(0), div, day, s_time, e_time))
    return result


DEMO_TIMETABLE = _full_week(DEMO_TIMETABLE)

DEMO_CAMERAS = [
    ("CAM-101-FRONT", "Room 101 Front Webcam", "0", "webcam", 1),
    ("CAM-101-DOOR", "Room 101 Door Phone RTSP", "rtsp://192.168.1.51:8554/live", "rtsp", 1),
    ("CAM-202-RTSP", "Lab 202 Phone RTSP Camera", "rtsp://192.168.1.50:8554/live", "rtsp", 1),
]

def hash_password(raw_pw: str) -> str:
    return hashlib.sha256(raw_pw.encode("utf-8")).hexdigest()

def overlaps_break(start_t: str, end_t: str) -> bool:
    return not (end_t <= BREAK_START or start_t >= BREAK_END)

def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def apply_full_week_timetable(conn):
    """Runs once per database (tracked by PRAGMA user_version; no table changes)."""
    if conn.execute("PRAGMA user_version").fetchone()[0] >= 1:
        return
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for class_id, course, subject, div, day, start, end in DEMO_TIMETABLE:
        if day not in WEEKDAYS:
            continue
        teacher = "USR-TCH-1" if course == "MCA" else "USR-TCH-2"
        conn.execute(
            """INSERT OR IGNORE INTO timetable
               (class_id, course_code, course_name, name, div_code, teacher_user_id, room_camera_id, days, start_time, end_time, created_at)
               VALUES (?, ?, ?, ?, ?, (SELECT user_id FROM users WHERE user_id=?), NULL, ?, ?, ?, ?)""",
            (class_id, course, subject, f"{course} ({div}) - {subject}", div, teacher, day, start, end, now_str))
        conn.execute("UPDATE timetable SET start_time=?, end_time=? WHERE class_id=?", (start, end, class_id))
        conn.execute(
            """INSERT OR IGNORE INTO enrollment (class_id, student_user_id, enrolled_at)
               SELECT ?, user_id, ? FROM users WHERE role='student' AND department=? AND div_code=?""",
            (class_id, now_str, course, div))
    conn.execute("PRAGMA user_version = 1")


def init_db():
    conn = get_db()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        user_id TEXT PRIMARY KEY,
        username TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('admin', 'teacher', 'student')),
        department TEXT NOT NULL DEFAULT 'MCA',
        div_code TEXT DEFAULT 'DIV-A',
        face_encoding BLOB,
        has_face INTEGER DEFAULT 0,
        photo_path TEXT,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS admins (
        admin_id TEXT PRIMARY KEY,
        user_id TEXT UNIQUE NOT NULL,
        access_level TEXT NOT NULL DEFAULT 'SUPER_ADMIN',
        created_at TEXT NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS teachers (
        teacher_id TEXT PRIMARY KEY,
        user_id TEXT UNIQUE NOT NULL,
        designation TEXT NOT NULL DEFAULT 'Faculty',
        created_at TEXT NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS cameras (
        camera_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        source TEXT NOT NULL,
        type TEXT NOT NULL,
        enabled INTEGER DEFAULT 1,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS timetable (
        class_id TEXT PRIMARY KEY,
        course_code TEXT NOT NULL,
        course_name TEXT NOT NULL,
        name TEXT NOT NULL,
        div_code TEXT NOT NULL,
        teacher_user_id TEXT,
        room_camera_id TEXT,
        days TEXT NOT NULL,
        start_time TEXT NOT NULL,
        end_time TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY (teacher_user_id) REFERENCES users(user_id) ON DELETE SET NULL,
        FOREIGN KEY (room_camera_id) REFERENCES cameras(camera_id) ON DELETE SET NULL
    );

    CREATE TABLE IF NOT EXISTS class_cameras (
        class_id TEXT NOT NULL,
        camera_id TEXT NOT NULL,
        assigned_at TEXT NOT NULL,
        PRIMARY KEY (class_id, camera_id),
        FOREIGN KEY (class_id) REFERENCES timetable(class_id) ON DELETE CASCADE,
        FOREIGN KEY (camera_id) REFERENCES cameras(camera_id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS enrollment (
        class_id TEXT NOT NULL,
        student_user_id TEXT NOT NULL,
        enrolled_at TEXT NOT NULL,
        PRIMARY KEY (class_id, student_user_id),
        FOREIGN KEY (class_id) REFERENCES timetable(class_id) ON DELETE CASCADE,
        FOREIGN KEY (student_user_id) REFERENCES users(user_id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS sessions (
        session_id TEXT PRIMARY KEY,
        class_id TEXT NOT NULL,
        camera_id TEXT NOT NULL,
        date TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'ACTIVE',
        manual INTEGER DEFAULT 0,
        started_at TEXT NOT NULL,
        ended_at TEXT,
        present INTEGER DEFAULT 0,
        error TEXT,
        FOREIGN KEY (class_id) REFERENCES timetable(class_id) ON DELETE CASCADE,
        FOREIGN KEY (camera_id) REFERENCES cameras(camera_id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS attendance (
        attendance_id TEXT PRIMARY KEY,
        student_user_id TEXT NOT NULL,
        class_id TEXT NOT NULL,
        camera_id TEXT,
        session_id TEXT,
        date TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('PRESENT', 'ABSENT', 'UNMARKED')),
        method TEXT NOT NULL,
        confidence REAL,
        snapshot_path TEXT,
        marked_at TEXT NOT NULL,
        FOREIGN KEY (student_user_id) REFERENCES users(user_id) ON DELETE CASCADE,
        FOREIGN KEY (class_id) REFERENCES timetable(class_id) ON DELETE CASCADE,
        FOREIGN KEY (camera_id) REFERENCES cameras(camera_id) ON DELETE SET NULL
    );

    CREATE TABLE IF NOT EXISTS review_queue (
        review_id TEXT PRIMARY KEY,
        camera_id TEXT NOT NULL,
        class_id TEXT NOT NULL,
        suggested_user_id TEXT,
        resolved_user_id TEXT,
        detected_name TEXT,
        reason TEXT NOT NULL,
        date TEXT NOT NULL,
        timestamp TEXT NOT NULL,
        score REAL,
        image_base64_crop TEXT,
        snapshot_path TEXT,
        status TEXT NOT NULL DEFAULT 'PENDING',
        resolved_at TEXT,
        FOREIGN KEY (camera_id) REFERENCES cameras(camera_id) ON DELETE CASCADE,
        FOREIGN KEY (class_id) REFERENCES timetable(class_id) ON DELETE CASCADE,
        FOREIGN KEY (suggested_user_id) REFERENCES users(user_id) ON DELETE SET NULL
    );

    CREATE TABLE IF NOT EXISTS locations (
        user_id TEXT PRIMARY KEY,
        last_camera_id TEXT NOT NULL,
        camera_name TEXT NOT NULL,
        timestamp TEXT NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
        FOREIGN KEY (last_camera_id) REFERENCES cameras(camera_id) ON DELETE CASCADE
    );
    """)
    # Seed only a brand-new database, so rows you delete stay deleted.
    if not conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
        seed_demo_data(conn)
    apply_full_week_timetable(conn)
    conn.commit()
    conn.close()

def seed_demo_data(conn):
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn.execute(
        """INSERT OR IGNORE INTO users
           (user_id, username, name, password_hash, role, department, div_code, has_face, created_at)
           VALUES (?, ?, ?, ?, 'admin', 'Administration', NULL, 0, ?)""",
        ("USR-ADMIN-1", "admin", "System Admin", hash_password("admin123"), now_str)
    )
    conn.execute(
        """INSERT OR IGNORE INTO admins (admin_id, user_id, access_level, created_at)
           VALUES (?, ?, 'SUPER_ADMIN', ?)""",
        ("ADM-01", "USR-ADMIN-1", now_str)
    )

    conn.execute(
        """INSERT OR IGNORE INTO users
           (user_id, username, name, password_hash, role, department, div_code, has_face, created_at)
           VALUES (?, ?, ?, ?, 'teacher', 'MCA', NULL, 0, ?)""",
        ("USR-TCH-1", "prof.mehta", "Prof. R. Mehta", "!", now_str)  # STAFF DISABLED, was: hash_password("teacher123")
    )
    # STAFF DISABLED
#     conn.execute(
#         """INSERT OR IGNORE INTO teachers (teacher_id, user_id, designation, created_at)
#            VALUES (?, ?, 'Associate Professor', ?)""",
#         ("TCH-01", "USR-TCH-1", now_str)
#     )

    conn.execute(
        """INSERT OR IGNORE INTO users
           (user_id, username, name, password_hash, role, department, div_code, has_face, created_at)
           VALUES (?, ?, ?, ?, 'teacher', 'MBA', NULL, 0, ?)""",
        ("USR-TCH-2", "prof.desai", "Prof. A. Desai", "!", now_str)  # STAFF DISABLED, was: hash_password("teacher123")
    )
    # STAFF DISABLED
#     conn.execute(
#         """INSERT OR IGNORE INTO teachers (teacher_id, user_id, designation, created_at)
#            VALUES (?, ?, 'Assistant Professor', ?)""",
#         ("TCH-02", "USR-TCH-2", now_str)
#     )

    for cam_id, cam_name, src, ctype, enabled in DEMO_CAMERAS:
        conn.execute(
            "INSERT OR IGNORE INTO cameras (camera_id, name, source, type, enabled, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (cam_id, cam_name, src, ctype, enabled, now_str)
        )

    for class_id, c_code, c_name, div_code, day_of_week, start_t, end_t in DEMO_TIMETABLE:
        if overlaps_break(start_t, end_t):
            continue
        t_uid = "USR-TCH-1" if c_code == "MCA" else "USR-TCH-2"
        full_title = f"{c_code} ({div_code}) - {c_name}"
        conn.execute(
            """INSERT OR IGNORE INTO timetable
               (class_id, course_code, course_name, name, div_code, teacher_user_id, room_camera_id, days, start_time, end_time, created_at)
               VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)""",
            (class_id, c_code, c_name, full_title, div_code, t_uid, day_of_week, start_t, end_t, now_str)
        )
