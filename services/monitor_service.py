"""Continuous monitoring: watches every enabled camera of every class that is running today."""
import time
import datetime
import threading
import traceback
import numpy as np
from db import get_db
from services.camera_service import get_frame
from services.vision_service import extract_faces, match_student, MATCH_THRESHOLD
from services.attendance_service import record_face

INTERVAL = 1.0          # pause between passes (keep below camera_service.IDLE_AFTER)
CONFIRM = 2             # sightings needed before anything is recorded
CONFIRM_WINDOW = 15.0   # ...within this many seconds

_sessions = {}          # session_id -> memory of who was seen / already flagged
status = {}             # session_id -> {"last_check": str, "cameras": {id: text}}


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
    conn = get_db()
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

    for r in rows:
        sid = r["session_id"]
        memory = _sessions.setdefault(sid, {"pending": [], "flagged": []})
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


def _loop():
    while True:
        try:
            check_once()
        except Exception:
            traceback.print_exc()
        time.sleep(INTERVAL)


def start_monitor():
    threading.Thread(target=_loop, daemon=True).start()
