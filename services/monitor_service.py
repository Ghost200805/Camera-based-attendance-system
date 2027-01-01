
import time
import datetime
import threading
import traceback
import numpy as np
from db import get_db, expire_sessions
from services.camera_service import get_frame
from services.attendance_window import close_due_windows
from services.vision_service import extract_faces, match_student, MATCH_THRESHOLD
from services.attendance_service import record_face, load_flags

INTERVAL = 1.0        
CONFIRM = 2            
CONFIRM_WINDOW = 15.0  

_sessions = {}       
status = {}             


def _same(a, b):
    return float(np.dot(a, b)) >= MATCH_THRESHOLD


def _confirmed(memory, uid, desc):
    """True once the same person has been seen CONFIRM times."""
    now = time.time()
    memory["pending"] = [p for p in memory["pending"] if now - p["at"] <= CONFIRM_WINDOW]
    for p in memory["pending"]:
        if p["uid"] == uid and (uid or _same(p["desc"], desc)):
            p.update(count=p["count"] + 1, at=now, desc=desc)
            return p["count"] >= CONFIRM
    memory["pending"].append({"uid": uid, "desc": desc, "count": 1, "at": now})
    return CONFIRM <= 1


def check_once():
    close_due_windows()
    conn = get_db()
    if conn.execute("SELECT 1 FROM sessions WHERE status='ACTIVE' AND date<?", (datetime.date.today().isoformat(),)).fetchone():
        expire_sessions(conn)
        conn.commit()
    rows = conn.execute(
        "SELECT s.session_id, s.class_id, c.camera_id, c.name, c.source FROM sessions s "
        "JOIN class_cameras cc ON cc.class_id=s.class_id JOIN cameras c ON c.camera_id=cc.camera_id "
        "WHERE s.status='ACTIVE' AND s.date=? AND c.enabled=1", (datetime.date.today().isoformat(),)).fetchall()
    conn.close()
    running = {r["session_id"] for r in rows}
    for sid in list(_sessions):
        if sid not in running:
            _sessions.pop(sid, None)
            status.pop(sid, None)

    for sid in running:
        if sid in status:
            enabled = {r["camera_id"] for r in rows if r["session_id"] == sid}
            status[sid]["cameras"] = {k:v for k,v in status[sid]["cameras"].items() if k in enabled}
    for r in rows:
        sid = r["session_id"]
        if sid not in _sessions:
            _sessions[sid] = {"pending": [], "flagged": load_flags(sid)}
        memory = _sessions[sid]
        info = status.setdefault(sid, {"last_check": None, "cameras": {}})
        frame, state = get_frame(r["source"])
        if frame is None:
            info["cameras"][r["camera_id"]] = "connecting" if state == "connecting" else "No camera detected"
            continue
        faces = extract_faces(frame)
        seen = set()
        for desc, bbox in faces:
            matched, confidence = match_student(desc)
            uid = matched["user_id"] if matched else None
            if uid in seen:
                uid, matched = None, None
            if uid:
                seen.add(uid)
            if _confirmed(memory, uid, desc):
                record_face(r, frame, desc, bbox, matched, confidence, memory["flagged"])
        info["cameras"][r["camera_id"]] = f"{len(faces)} face(s) in view"
        info["last_check"] = datetime.datetime.now().strftime("%H:%M:%S")


def _loop(stop):
    while not stop.is_set():
        try:
            check_once()
        except Exception:
            traceback.print_exc()
        stop.wait(INTERVAL)


def start_monitor():
    stop = threading.Event()
    thread = threading.Thread(target=_loop, args=(stop,), daemon=True)
    thread.start()
    return stop, thread
