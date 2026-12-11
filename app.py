import os
from http.server import ThreadingHTTPServer
from db import init_db
from routes import AttendanceHandler
from services.vision_service import upgrade_old_encodings
from services.monitor_service import start_monitor


def run_server(port: int = 5000):
    init_db()
    upgrade_old_encodings()
    start_monitor()
    # Local only by default. Set HOST=0.0.0.0 to open it to your network.
    server = ThreadingHTTPServer((os.environ.get("HOST", "127.0.0.1"), port), AttendanceHandler)
    print(f"Campus Face Attendance running on http://localhost:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped cleanly.")
    finally:
        server.server_close()


if __name__ == "__main__":
    run_server(int(os.environ.get("PORT", "5000")))
