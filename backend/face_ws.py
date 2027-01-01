
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from security import verify_access_token
from database import get_db_connection
from face_monitor import FaceMonitor
from rule_engine import process_event
from monitoring_config import CONSENT_VERSION


FACE_EVENT_DESCRIPTIONS = {
    "face_absent": "No face was detected during this interval.",
    "multiple_faces": "More than one face was detected during this interval.",
    "looking_away": "The student's eyes were turned away from the screen or not visible.",
    "head_tilt": "The student's head was tilted sideways (eye-line angle).",
}

router = APIRouter()

MAX_FRAME_SIZE = 2 * 1024 * 1024  # 2 MB


def validate_active_session(student_id, session_id):
    """
    Verify session ownership, active status and consent.
    """

    conn = get_db_connection()

    try:
        result = conn.execute(
            """
            SELECT
                s.id,
                s.exam_id,
                s.status,
                c.consent_given,
                c.consent_version
            FROM exam_sessions s
            LEFT JOIN consent c
                ON s.student_id = c.student_id
                AND s.exam_id = c.exam_id
            WHERE s.id = ?
              AND s.student_id = ?
            """,
            (session_id, student_id)
        ).fetchone()

        if result is None:
            return False, "Examination session not found"

        if result["status"] != "active":
            return False, "Examination session is not active"

        if result["consent_given"] != 1:
            return False, "Valid student consent is required"
        if result["consent_version"] != CONSENT_VERSION:
            return False, "Updated monitoring consent is required"

        return True, result["exam_id"]

    finally:
        conn.close()


def get_session_status(session_id):
    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT status FROM exam_sessions WHERE id = ?",
            (session_id,)
        ).fetchone()
        return row["status"] if row else None
    finally:
        conn.close()


def save_face_event(session_id, student_id, event):
    """
    Save a completed face or gaze interval,
    run the rule engine and the warning limit.
    Stream frames are not stored; event screenshots use the evidence API.
    """

    conn = get_db_connection()

    try:
        # Recheck session ownership, active status and consent.
        session = conn.execute(
            """
            SELECT s.id
            FROM exam_sessions s
            INNER JOIN consent c
                ON s.student_id = c.student_id
                AND s.exam_id = c.exam_id
            WHERE s.id = ?
              AND s.student_id = ?
              AND s.status = 'active'
              AND c.consent_given = 1
              AND c.consent_version = ?
            """,
            (session_id, student_id, CONSENT_VERSION)
        ).fetchone()

        if session is None:
            return False

        metadata = {
            "start_time": event["start_time"],
            "end_time": event["end_time"]
        }

        # Gaze: "eyes_not_visible" / "looked_left" / "looked_right" /
        # "looked_up" / "looked_down" (up/down from iris landmarks);
        # head tilt: "tilted_left" / "tilted_right" plus the largest angle.
        if event.get("reason"):
            metadata["reason"] = event["reason"]
        if event.get("peak_value") is not None:
            metadata["peak_angle_degrees"] = event["peak_value"]

        cursor = conn.execute(
            """
            INSERT INTO events (
                session_id,
                event_type,
                description,
                duration_seconds,
                metadata
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                session_id,
                event["event"],
                FACE_EVENT_DESCRIPTIONS.get(event["event"]),
                event["duration_seconds"],
                json.dumps(metadata)
            )
        )

        event_id = cursor.lastrowid

        outcome = process_event(
            conn,
            session_id,
            event_id,
            event["event"],
            event["duration_seconds"]
        )

        conn.commit()

        return {
            "event_id": event_id,
            "alerts_generated": outcome["alerts"],
            "warning_counted": outcome["warning_counted"],
            "warning_count": outcome["warning_count"],
            "max_warnings": outcome["max_warnings"],
            "session_terminated": outcome["session_terminated"]
        }

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def finish_face_monitoring(monitor, session_id, student_id):
    """
    Close and save any unfinished face / gaze intervals
    when monitoring disconnects.
    """

    events = monitor.finish()

    if not events:
        return None

    valid, result = validate_active_session(
        student_id,
        session_id
    )

    if not valid:
        return {
            "saved": False,
            "reason": result
        }

    return [
        save_face_event(session_id, student_id, event)
        for event in events
    ]

@router.websocket("/ws/face-monitor")
async def face_monitor_socket(websocket: WebSocket):

    await websocket.accept()

    try:
        # STEP 1: Receive JWT as the first message.
        auth_data = await websocket.receive_json()

        token = auth_data.get("token")

        if not token:
            await websocket.send_json({
                "authenticated": False,
                "message": "Authentication token is missing"
            })
            await websocket.close(code=1008)
            return

        payload = verify_access_token(token)

        if (
            payload is None
            or not payload.get("sub")
            or payload.get("role") != "student"
        ):
            await websocket.send_json({
                "authenticated": False,
                "message": "Valid student authentication is required"
            })
            await websocket.close(code=1008)
            return

        try:
            student_id = int(payload["sub"])

            if student_id <= 0:
                raise ValueError()

        except (ValueError, TypeError):
            await websocket.send_json({
                "authenticated": False,
                "message": "Invalid student ID"
            })
            await websocket.close(code=1008)
            return

        # STEP 2: Receive session ID as the second message.
        session_data = await websocket.receive_json()

        try:
            session_id = int(session_data.get("session_id"))

            if session_id <= 0:
                raise ValueError()

        except (ValueError, TypeError):
            await websocket.send_json({
                "authenticated": False,
                "message": "A valid session ID is required"
            })
            await websocket.close(code=1008)
            return

        # STEP 3: Verify session ownership, status and consent.
        valid, result = validate_active_session(
            student_id,
            session_id
        )

        if not valid:
            await websocket.send_json({
                "authenticated": False,
                "message": result
            })
            await websocket.close(code=1008)
            return

        # STEP 4: Only now initialize frame processing.
        # (Loading B2's iris landmark model takes ~0.1 s: done off the event loop.)
        monitor = await run_in_threadpool(FaceMonitor)

        await websocket.send_json({
            "authenticated": True,
            "session_validated": True,
            "message": "Consent and active examination session verified",
            "session_id": session_id,
            "frame_processing": True,
            # "landmarks" = B2's iris tracking, "haar" = OpenCV fallback
            "gaze_source": monitor.gaze_source
        })

        # STEP 5: Receive and process binary image frames.
        while True:

            message = await websocket.receive()

            if message["type"] == "websocket.disconnect":
                try:
                    result = finish_face_monitoring(
                        monitor,
                        session_id,
                        student_id
                    )
                    print("Final face event result:", result)

                except Exception as error:
                    print("Unable to save final face event:", error)

                break

            frame_bytes = message.get("bytes")

            if frame_bytes is None:
                await websocket.send_json({
                    "error": "Only binary image frames are accepted"
                })
                await websocket.close(code=1003)
                return

            if len(frame_bytes) == 0 or len(frame_bytes) > MAX_FRAME_SIZE:
                await websocket.send_json({
                    "error": "Invalid frame size"
                })
                await websocket.close(code=1009)
                return

            # Recheck consent and session before processing each frame.
            # (Database and OpenCV work runs in a worker thread so one
            # student's frame never blocks everyone else's connection.)
            valid, result = await run_in_threadpool(
                validate_active_session,
                student_id,
                session_id
            )

            if not valid:
                # Ended by the warning limit (e.g. via a browser event):
                # tell the page to submit the exam.
                if await run_in_threadpool(get_session_status, session_id) == "terminated":
                    await websocket.send_json({
                        "type": "terminate",
                        "reason": "warning_limit",
                        "message": "Monitoring warning limit reached."
                    })
                else:
                    await websocket.send_json({
                        "error": result,
                        "frame_processing": False
                    })
                await websocket.close(code=1008)
                return

            try:
                detection = await run_in_threadpool(
                    monitor.process_frame,
                    frame_bytes
                )

            except (ValueError, Exception) as error:
                await websocket.send_json({
                    "error": "Unable to process image frame"
                })
                await websocket.close(code=1003)
                return

            response = {
                "face_count": detection["face_count"],
                "face_status": detection["face_status"],
                "faces": detection["faces"],
                # Eye gaze (one face only): LOOKING_AT_SCREEN | LOOKING_AWAY | EYES_NOT_VISIBLE
                # direction: left / right, or up / down (iris landmarks only)
                "gaze_status": detection.get("gaze_status"),
                "gaze_direction": detection.get("gaze_direction"),
                "gaze_calibrated": detection.get("gaze_calibrated"),
                "gaze_source": detection.get("gaze_source"),
                # Head tilt (one face, both pupils): LEVEL | TILTED, angle in degrees
                "tilt_status": detection.get("tilt_status"),
                "tilt_direction": detection.get("tilt_direction"),
                "tilt_angle": detection.get("tilt_angle"),
                "event": detection["event"]
            }

            # STEP 6: Store completed intervals (face absent, multiple faces,
            # looking away). One frame can close more than one.
            terminated = False

            for closed in detection.get("events") or (
                [detection["event"]] if detection["event"] else []
            ):
                saved_event = await run_in_threadpool(
                    save_face_event,
                    session_id,
                    student_id,
                    closed
                )

                response["database_result"] = saved_event

                if saved_event and saved_event.get("session_terminated"):
                    terminated = True
                    break

            await websocket.send_json(response)

            # STEP 7: An interval hit the warning limit: end the exam.
            if terminated:
                await websocket.send_json({
                    "type": "terminate",
                    "reason": "warning_limit",
                    "message": "Monitoring warning limit reached."
                })
                await websocket.close(code=1000)
                return

    except WebSocketDisconnect:
        print("Face monitoring WebSocket disconnected")

        if "monitor" in locals():
            try:
                result = finish_face_monitoring(
                    monitor,
                    session_id,
                    student_id
                )
                print("Final face event result:", result)

            except Exception as error:
                print("Unable to save final face event:", error)

    except Exception as error:
        print("Face monitoring WebSocket error:", error)

        try:
            await websocket.close(code=1011)
        except RuntimeError:
            pass

    finally:
        # Release the iris landmark model for this connection.
        if "monitor" in locals():
            monitor.close()
