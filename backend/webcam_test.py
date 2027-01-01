
import cv2

from face_monitor import FaceMonitor


def main():
    cap = cv2.VideoCapture(0)

    if not cap.isOpened():
        print("ERROR: Could not access webcam")
        return

    monitor = FaceMonitor()

    print("Gaze source:", monitor.gaze_source,
          "(landmarks = B2 iris tracking, haar = OpenCV fallback)")
    print("Webcam monitoring started.")
    print("Press Q in the webcam window to stop.")

    try:
        while True:
            success, frame = cap.read()

            if not success:
                print("Could not read webcam frame")
                break

            # Encode the webcam frame
            encoded, buffer = cv2.imencode(".jpg", frame)

            if not encoded:
                continue

            # Process frame using FaceMonitor
            result = monitor.process_frame(buffer.tobytes())

            status = result["face_status"]
            face_count = result["face_count"]
            gaze = result.get("gaze_status") or "-"
            if result.get("gaze_direction"):
                gaze += f" ({result['gaze_direction']})"
            ratio = result.get("gaze_ratio")
            v_ratio = result.get("gaze_vertical_ratio")
            source = result.get("gaze_source") or "-"
            calibrated = "calibrated" if result.get("gaze_calibrated") else "calibrating"

            tilt = result.get("tilt_status") or "-"
            if result.get("tilt_angle") is not None:
                tilt += f" {result['tilt_angle']:+.0f} deg"
            if result.get("tilt_direction"):
                tilt += f" ({result['tilt_direction']})"

            print(
                f"Status: {status} | Faces: {face_count} | Gaze: {gaze} | "
                f"Tilt: {tilt} | "
                f"Eye h/v: {ratio if ratio is not None else '-'}/"
                f"{v_ratio if v_ratio is not None else '-'} [{source}] ({calibrated})"
            )

            # Draw detected face rectangles
            for face in result["faces"]:
                x = face["x"]
                y = face["y"]
                w = face["width"]
                h = face["height"]

                cv2.rectangle(
                    frame,
                    (x, y),
                    (x + w, y + h),
                    (0, 255, 0),
                    2
                )

            # Display detection status
            cv2.putText(
                frame,
                f"{status} | Faces: {face_count}",
                (20, 35),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (0, 255, 0),
                2
            )

            cv2.putText(
                frame,
                f"Gaze: {gaze}",
                (20, 65),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (0, 255, 0) if gaze.startswith("LOOKING_AT_SCREEN") else (0, 0, 255),
                2
            )

            cv2.putText(
                frame,
                f"Tilt: {tilt}",
                (20, 95),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (0, 0, 255) if tilt.startswith("TILTED") else (0, 255, 0),
                2
            )

            # Print intervals (face absent, multiple faces, looking away,
            # head tilt) when they end
            for event in result.get("events") or []:
                print("EVENT:", event)

            cv2.imshow("ExamGuard - Face Monitoring Test", frame)

            if cv2.waitKey(1) & 0xFF == ord("q"):
                break

    finally:
        monitor.close()
        cap.release()
        cv2.destroyAllWindows()
        print("Webcam monitoring stopped.")


if __name__ == "__main__":
    main()
