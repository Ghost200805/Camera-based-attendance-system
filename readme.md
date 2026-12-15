
# Campus CCTV Smart Attendance System

A camera-based student attendance management and location tracking system developed using **Python, SQLite, OpenCV, YuNet, SFace, and RTSP camera integration**.

The system uses computer vision techniques for face detection and recognition to automate student attendance, monitor classroom camera feeds, identify unknown or wrong-class detections, and maintain students' last-seen camera locations.

It features a browser-based interface, a modular Python backend, and an SQLite database for managing students, classes, cameras, attendance records, and location information.

---

## Table of Contents

- [Project Overview](#project-overview)
- [Features](#features)
- [System Architecture](#system-architecture)
- [Technologies Used](#technologies-used)
- [Project Structure](#project-structure)
- [Default Login Credentials](#default-login-credentials)
- [Installation and Setup](#installation-and-setup)
- [RTSP Camera Configuration](#rtsp-camera-configuration)
- [Attendance Workflow](#attendance-workflow)
- [Database Structure](#database-structure)
- [Privacy and Security](#privacy-and-security)
- [Future Enhancements](#future-enhancements)
- [Conclusion](#conclusion)

---

## Project Overview

The Campus CCTV Smart Attendance System is an automated attendance management and person-location tracking application developed using Python, SQLite (`attendance.db`), OpenCV, and OpenCV Zoo ONNX models.

The system uses:

- **YuNet:** Face detection.
- **SFace:** Facial feature extraction and face recognition.
- **OpenCV:** Image processing and camera integration.
- **SQLite:** Database management and data storage.
- **RTSP:** Live camera stream integration.

The application consists of:

- A multi-threaded HTTP backend (`app.py`).
- A browser-based single-page interface (`templates/index.html`).
- A modular backend architecture for database management, API routing, and application services.
- ONNX models for face detection and recognition.

The system supports RTSP-enabled CCTV cameras, local webcams, and mobile phones running RTSP camera applications on the same network.

---

## Features

### 1. Role-Based Authentication

The application currently provides separate workspaces for Admin and Student users.

**Admin Portal**

- Schedule classes, including custom test slots.
- Enforce the 12:30 PM to 1:30 PM lunch break restriction.
- Allot cameras to scheduled classes.
- Start and complete class sessions.
- View live footage from cameras allotted to active classes.
- Perform entry scans using camera feeds.
- Manage students, teachers, and camera configurations.
- Review unidentified and wrong-class face detections.
- Manage application users and system data.

**Student Portal**

- Filter students by course (MCA / MBA).
- Filter students by division (DIV-A / DIV-B).
- View live classroom roster status.
- Inspect completed class attendance records.
- Browse an Excel-style weekly timetable.
- View personal attendance logs.

**Note:** Teacher sign-in is currently disabled in the code. Faculty names remain available on timetable slots.

### 2. Student Registration and Face Enrollment

The system provides a student registration module with facial enrollment functionality.

- Register students with personal details and login credentials.
- Upload student photographs or capture faces using live RTSP camera frames.
- Detect faces using OpenCV YuNet.
- Extract facial descriptors using SFace.
- Store facial encodings in the SQLite database.
- Save annotated face snapshots in `static/captured/`.
- Automatically enroll students in timetable classes matching their course and division.

### 3. Live CCTV and RTSP Camera Monitoring

The application supports real-time camera monitoring through RTSP streams and local camera sources.

- Supports RTSP-enabled CCTV cameras.
- Supports local webcams.
- Allows mobile phones to act as IP cameras through RTSP camera applications.
- Allows administrators to allot specific cameras to scheduled classes.
- Displays live camera previews when an administrator starts a class session.
- Streams RTSP sources over TCP through the `/api/rtsp_preview` endpoint.
- Displays camera information for all cameras allotted to active classes.

This functionality allows administrators to verify camera connectivity and live footage before performing attendance scans.

### 4. Automated Face Recognition and Attendance

The system uses facial recognition to automate student attendance.

**Working Process:**

1. Capture an image from the selected camera.
2. Detect faces using YuNet.
3. Extract facial descriptors using SFace.
4. Compare the extracted descriptors against registered student face encodings.
5. Identify the matching student using the `match_student()` function.
6. Verify whether the student is enrolled in the active class.
7. Mark eligible students as `PRESENT`.
8. Update the student's last-seen camera location and timestamp.

### 5. Unidentified and Wrong-Class Detection

The application maintains a review queue for faces that cannot be matched with students enrolled in the active class.

It identifies two categories:

| Detection Type | Description |
|---|---|
| `UNIDENTIFIED_UNKNOWN` | A detected face does not match any registered student. |
| `UNIDENTIFIED_WRONG_CLASS` | A detected face belongs to a registered student who is not enrolled in the active class. |

**Review Queue Features:**

- Capture and store detection snapshots.
- Record unidentified entries in the `review_queue` table.
- Allow administrators to review detected entries.
- Provide options to dismiss reviewed detections.

### 6. Last-Seen Student Location Tracking

The application includes a camera-based person-location tracking feature.

- Identifies registered students through facial recognition.
- Updates each student's most recent camera sighting.
- Records the corresponding camera and timestamp.
- Stores the latest location information in the `locations` table.

This allows authorized administrators to view the most recently recorded camera location of a recognized student.

### 7. Class Scheduling and Session Management

Administrators can schedule classes and assign cameras to them.

**Class Session Workflow:**

- Create and manage timetable slots.
- Assign cameras to scheduled classes.
- Start a class session.
- Create an active session record.
- Display live camera previews.
- Perform attendance scans.
- Complete the class session.
- Optionally mark remaining unmarked students as `ABSENT`.

Session statuses:

- `ACTIVE`
- `COMPLETED`

---

## System Architecture

The application follows a modular architecture that separates database operations, API routing, business logic, camera handling, and computer vision processing.

### Main Components

| Component | Responsibility |
|---|---|
| `app.py` | Application entry point and HTTP server |
| `db/` | Database initialization and operations |
| `routes/` | API endpoint routing |
| `services/attendance_service.py` | Attendance-related operations |
| `services/camera_service.py` | Camera and RTSP operations |
| `services/crud.py` | Database CRUD operations |
| `services/monitor_service.py` | Monitoring functionality |
| `services/validation.py` | Input and data validation |
| `services/vision_service.py` | Face detection and recognition |
| `templates/` | Browser-based frontend |
| `static/` | Captured images and static assets |
| `models/` | ONNX face detection and recognition models |

### Face Recognition Workflow

```text
Camera / Uploaded Image
          |
          v
     Image Capture
          |
          v
   OpenCV Processing
          |
          v
    YuNet Face Detection
          |
          v
   SFace Feature Extraction
          |
          v
  Facial Descriptor Matching
          |
          v
    Student Identification
          |
          v
   Class Enrollment Check
          |
     +----+----+
     |         |
     v         v
  Enrolled   Not Enrolled /
   Student   Unknown Face
     |         |
     v         v
  Mark       Review Queue
  PRESENT    (Admin Review)
     |
     v
 Update Last-Seen Location
```

---

## Technologies Used

| Technology | Purpose |
|---|---|
| Python | Backend application development |
| SQLite | Database management |
| OpenCV | Image processing and computer vision |
| YuNet | Face detection |
| SFace | Face recognition and feature extraction |
| ONNX Models | Deep-learning model support |
| HTTP Server | Backend request handling |
| HTML | Frontend structure |
| CSS | User interface styling |
| JavaScript | Frontend functionality and API communication |
| RTSP | Live camera stream integration |

---

## Project Structure

```text
smart_attendance_system/
│
├── app.py
├── attendance.db
├── requirements.txt
├── test_system.py
│
├── db/
│   ├── __init__.py
│   └── database.py
│
├── routes/
│   ├── __init__.py
│   └── api_router.py
│
├── services/
│   ├── __init__.py
│   ├── attendance_service.py
│   ├── camera_service.py
│   ├── crud.py
│   ├── monitor_service.py
│   ├── validation.py
│   └── vision_service.py
│
├── models/
│   ├── face_detection_yunet_2023mar.onnx
│   └── face_recognition_sface_2021dec.onnx
│
├── templates/
│   └── index.html
│
└── static/
    └── captured/
```

**Note:** The SQLite database and captured images are initialized or generated during application execution.

If `face_recognition_sface_2021dec.onnx` is not included in the project archive, place the corresponding OpenCV Zoo model inside the `models/` directory alongside the YuNet model.

---

## Default Login Credentials

The application includes default demonstration credentials.

| Role | Username | Password |
|---|---|---|
| Admin | `admin` | `admin123` |
| Student | Registered username | Registered password |

**Teacher Login:** Currently disabled in the code. Faculty names such as `prof.mehta` and `prof.desai` remain available on timetable slots.

> **Security Warning:** These are development credentials. Change default credentials and configure appropriate authentication before deploying the application.

---

## Installation and Setup

Follow these steps to run the project locally.

### Prerequisites

Make sure the following are installed:

- Python 3.9 or later.
- pip (Python package manager).
- Git.
- A webcam or RTSP-compatible camera (optional for initial setup).

### Step 1: Clone the Repository

```bash
git clone https://github.com/YOUR-USERNAME/YOUR-REPOSITORY.git
```

Navigate to the project directory:

```bash
cd smart_attendance_system
```

### Step 2: Create a Virtual Environment

**Windows (PowerShell):**

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

**macOS / Linux:**

```bash
python -m venv venv
source venv/bin/activate
```

### Step 3: Install Dependencies

```bash
pip install -r requirements.txt
```

### Step 4: Configure ONNX Models

Ensure that both model files are available inside the `models/` directory:

```text
models/
├── face_detection_yunet_2023mar.onnx
└── face_recognition_sface_2021dec.onnx
```

These models are used for face detection and face recognition respectively.

### Step 5: Run the Application

Execute:

```bash
python app.py
```

The application initializes the SQLite database (`attendance.db` by default, or the path configured through `ATTENDANCE_DB`) and starts the backend server.

### Step 6: Open the Application

Open your browser and visit:

```text
http://localhost:5000
```

The Campus CCTV Smart Attendance System should now be accessible through its browser-based interface.

**Network Access (Optional):**

To allow access from other devices on the same local network, configure:

```bash
HOST=0.0.0.0
```

before starting `app.py`.

---

## RTSP Camera Configuration

The application supports testing with a mobile phone camera using an RTSP camera application.

### Setup Instructions

1. Connect your mobile phone and computer to the same Wi-Fi network or mobile hotspot.
2. Install and launch an RTSP camera application on your mobile phone.
3. Start the RTSP camera server from the mobile application.
4. Copy the generated RTSP stream URL.
5. Open the Campus CCTV Smart Attendance System in your browser.
6. Log in using the Admin credentials.
7. Navigate to the Cameras management section.
8. Add a new camera or update an existing camera.
9. Enter the mobile phone's RTSP URL as the camera source.
10. Allot the configured camera to a scheduled class.
11. Click **Start Class** to initiate the session.
12. Verify that the live RTSP camera footage appears in the administrator workspace.
13. Test student registration and attendance scanning using the live camera feed.

### Example RTSP URL

```text
rtsp://192.168.1.100:8554/live
```

The actual IP address, port, and stream path depend on the RTSP camera application being used.

**Important:** Ensure that your firewall and network configuration allow communication between the computer and the mobile camera.

---

## Database Structure

The application uses SQLite for storing and managing system information.

The database is initialized through the `init_db()` function when the application starts.

The following tables are created and managed:

| Table | Purpose |
|---|---|
| `users` | Stores user accounts and student face encodings |
| `admins` | Stores administrator-related records |
| `teachers` | Stores teacher-related records |
| `cameras` | Stores camera configurations and sources |
| `timetable` | Stores scheduled class information |
| `class_cameras` | Maps cameras to scheduled classes |
| `enrollment` | Stores student class enrollment information |
| `sessions` | Stores active and completed class sessions |
| `attendance` | Stores student attendance records |
| `review_queue` | Stores unidentified and wrong-class detections |
| `locations` | Stores students' last-seen camera locations |

The application also inserts default demonstration data when a fresh database is initialized.

---

## Attendance Workflow

The system processes attendance through the following workflow:

1. The administrator schedules a class.
2. Cameras are allotted to the scheduled class.
3. The administrator starts the class session.
4. The system displays live footage from the allotted cameras.
5. The administrator performs an entry scan.
6. YuNet detects faces in the captured frame.
7. SFace extracts facial descriptors.
8. The system compares the descriptors against registered student records.
9. The system verifies the student's enrollment in the active class.
10. Eligible students are marked `PRESENT`.
11. Unknown or wrong-class detections are added to the review queue.
12. The student's last-seen camera location is updated when recognized.
13. The administrator completes the class session.
14. Remaining unmarked students can optionally be marked `ABSENT`.

---

## Privacy and Security

Since this application processes facial data and student-location information, responsible deployment is important.

Before using the system in a real campus environment:

- Obtain appropriate consent for facial data collection and processing.
- Restrict access to authorized administrators.
- Use secure password storage and authentication practices.
- Protect RTSP camera credentials and stream URLs.
- Secure the database and captured face images.
- Define appropriate data retention and deletion policies.
- Follow applicable privacy and data protection regulations.

Default demonstration credentials should never be used in a production deployment.

---

## Future Enhancements

Potential improvements for future versions include:

- Enable and complete the Teacher Portal.
- Add attendance analytics and visual dashboards.
- Generate downloadable attendance reports in Excel and PDF formats.
- Add email or notification alerts for attendance events.
- Introduce improved camera management and monitoring.
- Add advanced administrative reporting.
- Implement stronger authentication and role-based permissions.
- Add deployment support for larger campus networks.

---

## Conclusion

The Campus CCTV Smart Attendance System provides an integrated solution for campus attendance management using computer vision and facial recognition technology.

By combining Python, SQLite, OpenCV, YuNet, SFace, and RTSP camera integration, the application supports student registration, automated attendance marking, class scheduling, live camera monitoring, unidentified face detection, wrong-class detection, and last-seen location tracking.

Its modular architecture separates database management, API routing, camera operations, and computer vision processing, making the application easier to maintain and extend.

The project aims to reduce manual attendance work while providing a centralized platform for managing classroom attendance and camera-based student identification.

---

**Project Status:** Core application features and the described implementation scope have been completed. Further testing under real campus CCTV conditions, privacy safeguards, and deployment configuration can be performed before production use.

**Developed using Python, OpenCV, SQLite, and Computer Vision.**
