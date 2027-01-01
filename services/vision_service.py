
import os
import base64
import hashlib
import binascii
import threading
import numpy as np
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", str(50_000_000))
import cv2
from db import get_db

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MODEL_DIR = os.path.join(PROJECT_ROOT, "models")
DETECTOR_PATH = os.path.join(MODEL_DIR, "face_detection_yunet_2023mar.onnx")
RECOGNIZER_PATH = os.path.join(MODEL_DIR, "face_recognition_sface_2021dec.onnx")

RECOGNIZER_SHA256 = "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"
MATCH_THRESHOLD = 0.40   # cosine similarity; OpenCV's suggested minimum is 0.363
MATCH_MARGIN = 0.05      # best must beat the runner-up by this much
DESCRIPTOR_BYTES = 128 * 4

_lock = threading.Lock()
_detector = None
_recognizer = None


def _join_model_parts():
    """The recognition model ships in two pieces; join them once."""
    if os.path.isfile(RECOGNIZER_PATH):
        return
    parts = [RECOGNIZER_PATH + ".part1", RECOGNIZER_PATH + ".part2"]
    missing = [os.path.basename(p) for p in parts if not os.path.isfile(p)]
    if missing:
        raise RuntimeError(f"Missing in models/: {', '.join(missing)}. Extract BOTH zip files into the same place.")
    data = b""
    for part in parts:
        with open(part, "rb") as f:
            data += f.read()
    if hashlib.sha256(data).hexdigest() != RECOGNIZER_SHA256:
        raise RuntimeError("Face model pieces are damaged. Extract both zip files again.")
    with open(RECOGNIZER_PATH + ".tmp", "wb") as f:
        f.write(data)
    os.replace(RECOGNIZER_PATH + ".tmp", RECOGNIZER_PATH)


def _load():
    global _detector, _recognizer
    if _detector is None:
        _join_model_parts()
        detector = cv2.FaceDetectorYN.create(DETECTOR_PATH, "", (320, 320), 0.8)
        _recognizer = cv2.FaceRecognizerSF.create(RECOGNIZER_PATH, "")
        _detector = detector


def decode_base64_image(data_url: str):
    if not isinstance(data_url, str):
        raise ValueError("Select a JPG or PNG photo.")
    try:
        encoded = data_url.split(",", 1)[1] if "," in data_url else data_url
        arr = np.frombuffer(base64.b64decode(encoded, validate=True), np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR) if arr.size else None
    except (binascii.Error, ValueError, AttributeError, cv2.error):
        img = None
    if img is None:
        raise ValueError("The image could not be read. Use a JPG or PNG photo.")
    return img


def encode_jpeg(img, quality: int = 80) -> bytes:
    _, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    return buf.tobytes()


def encode_image_b64(img) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(encode_jpeg(img, 92)).decode("ascii")


def extract_faces(bgr_img, group=False):
    """Returns [(descriptor, (x, y, w, h))], largest face first."""
    h, w = bgr_img.shape[:2]
    with _lock:
        _load()
        # Check several sizes (distant and close-up faces) and merge the findings.
        found = []  # (box in original pixels, image, detection row)
        sizes = (2560, 1280, 640, 320) if group else (1280, 640, 320)
        previous = None
        for side in sizes:
            scale = min(1.0, side / max(h, w))
            if scale == previous:
                continue
            previous = scale
            small = cv2.resize(bgr_img, (max(1, int(w * scale)), max(1, int(h * scale))))
            _detector.setInputSize((small.shape[1], small.shape[0]))
            _, rows = _detector.detect(small)
            for row in (rows if rows is not None else []):
                box = [v / scale for v in row[:4]]
                if min(row[2], row[3]) >= 30 and not any(_overlap(box, f[0]) > 0.4 for f in found):
                    found.append((box, small, row))
        results = []
        for box, small, row in sorted(found, key=lambda f: -f[0][2] * f[0][3]):
            desc = _recognizer.feature(_recognizer.alignCrop(small, row)).flatten().astype(np.float32)
            norm = np.linalg.norm(desc)
            if not np.isfinite(norm) or norm == 0:
                continue
            desc /= norm
            x, y = max(0, int(box[0])), max(0, int(box[1]))
            results.append((desc, (x, y, min(int(box[2]), w - x), min(int(box[3]), h - y))))
        return results


def _overlap(a, b):
    iw = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    ih = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    inter = iw * ih
    return inter / (a[2] * a[3] + b[2] * b[3] - inter or 1)


def face_index(conn):
    rows = conn.execute(
        "SELECT user_id, username, name, face_encoding FROM users "
        "WHERE role='student' AND has_face=1 AND face_encoding IS NOT NULL")
    index = []
    for row in rows:
        raw = row["face_encoding"]
        if not isinstance(raw, bytes) or len(raw) != DESCRIPTOR_BYTES:
            continue
        vector = np.frombuffer(raw, dtype=np.float32)
        norm = np.linalg.norm(vector)
        if np.isfinite(norm) and norm > 0:
            index.append((vector / norm, {k: row[k] for k in ("user_id", "username", "name")}))
    return index


def match_student(descriptor, threshold: float = MATCH_THRESHOLD, index=None):
    if index is None:
        conn = get_db()
        try:
            index = face_index(conn)
        finally:
            conn.close()
    scored = [(float(np.dot(descriptor, stored)), user["user_id"], user) for stored, user in index]

    if not scored:
        return None, 0.0
    scored.sort(key=lambda s: -s[0])
    best = scored[0]
    clear = len(scored) == 1 or best[0] - scored[1][0] >= MATCH_MARGIN
    score = round(max(best[0], 0.0), 4)
    return (best[2], score) if best[0] >= threshold and clear else (None, score)


def upgrade_old_encodings():
    """Rebuilds encodings made by the old colour-histogram method from the saved photos."""
    with _lock:
        _load()  # fail at startup, not mid-class, if a model file is missing
    conn = get_db()
    try:
        rows = conn.execute("SELECT user_id, has_face, face_encoding, photo_path FROM users "
                            "WHERE has_face=1 OR face_encoding IS NOT NULL").fetchall()
        for row in rows:
            raw = row["face_encoding"]
            if isinstance(raw, bytes) and len(raw) == DESCRIPTOR_BYTES:
                if not row["has_face"]:
                    conn.execute("UPDATE users SET has_face=1 WHERE user_id=?", (row["user_id"],))
                continue
            path = os.path.join(PROJECT_ROOT, "static", "captured", os.path.basename(row["photo_path"] or ""))
            img = cv2.imread(path) if os.path.isfile(path) else None
            faces = extract_faces(img) if img is not None else []
            if len(faces) != 1:
                print(f"Check the saved face for {row['user_id']}. No single usable photo found.")
                continue
            conn.execute("UPDATE users SET face_encoding=?, has_face=1 WHERE user_id=?",
                         (faces[0][0].tobytes(), row["user_id"]))
        conn.commit()
    finally:
        conn.close()
