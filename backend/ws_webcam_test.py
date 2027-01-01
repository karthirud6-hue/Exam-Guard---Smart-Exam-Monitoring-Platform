"""
Live end-to-end check (B2's test_ws_integration.py, tidied up):
your webcam -> the running server's WebSocket -> face + eye analysis ->
events and rule alerts saved in examguard.db.

Needs: the backend running (uvicorn main:app), a student who has given
consent and started an exam session. Get the token from /auth/login and the
session_id from POST /monitoring/sessions/start (both in Swagger at /docs).

Run from backend/:   venv\\Scripts\\python ws_webcam_test.py
Press Q in the video window to stop.
"""

import asyncio
import json
import time
from getpass import getpass

import cv2
import websockets

URI = "ws://127.0.0.1:8000/ws/face-monitor"
FRAME_WIDTH = 320          # same as the browser (monitoring.js)
JPEG_QUALITY = 60
FRAMES_PER_SECOND = 2


async def run():
    token = getpass("Student access token: ").strip()
    session_id = int(input("Active session_id: ").strip())

    async with websockets.connect(URI, max_size=None) as ws:
        await ws.send(json.dumps({"token": token}))
        await ws.send(json.dumps({"session_id": session_id}))

        reply = json.loads(await ws.recv())
        if not reply.get("authenticated"):
            print("Refused:", reply.get("message"))
            return
        print("Connected. Gaze source:", reply.get("gaze_source"))

        camera = cv2.VideoCapture(0)
        if not camera.isOpened():
            print("Unable to open webcam.")
            return

        print("Streaming. Press Q in the video window to stop.")
        try:
            while True:
                started = time.monotonic()
                ok, frame = camera.read()
                if not ok:
                    print("Unable to read a webcam frame.")
                    break

                height = int(frame.shape[0] * FRAME_WIDTH / frame.shape[1])
                small = cv2.resize(frame, (FRAME_WIDTH, height))
                ok, jpeg = cv2.imencode(
                    ".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY]
                )
                if not ok:
                    continue

                await ws.send(jpeg.tobytes())
                result = json.loads(await ws.recv())

                if result.get("type") == "terminate":
                    print("Server ended the exam:", result.get("message"))
                    break
                if result.get("error"):
                    print("Server error:", result["error"])
                    break

                gaze = result.get("gaze_status") or "-"
                if result.get("gaze_direction"):
                    gaze += f" ({result['gaze_direction']})"
                tilt = result.get("tilt_status") or "-"
                if result.get("tilt_angle") is not None:
                    tilt += f" {result['tilt_angle']:+.0f} deg"
                print(f"{result.get('face_status')} | gaze {gaze} | tilt {tilt}")

                saved = result.get("database_result")
                if saved:
                    print("  SAVED:", json.dumps(saved))

                cv2.imshow("ExamGuard - live WebSocket test", frame)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break

                # Keep to the browser's rate
                await asyncio.sleep(max(0, 1 / FRAMES_PER_SECOND - (time.monotonic() - started)))
        finally:
            camera.release()
            cv2.destroyAllWindows()


if __name__ == "__main__":
    asyncio.run(run())
