from reports.ai_report_agent import generate_integrity_report
from reports.report_storage import save_report

test_sessions = [
    {
        "session_id": "LOW_001",
        "student": "Demo Student 1",
        "integrity_score": 90,
        "risk_level": "Low",
        "events": [
            {
                "event_type": "looking_away",
                "duration_seconds": 1.5,
                "description": "Student briefly looked away."
            }
        ]
    },
    {
        "session_id": "MEDIUM_001",
        "student": "Demo Student 2",
        "integrity_score": 65,
        "risk_level": "Medium",
        "events": [
            {
                "event_type": "looking_away",
                "duration_seconds": 5,
                "description": "Student repeatedly looked away."
            },
            {
                "event_type": "face_absent",
                "duration_seconds": 8,
                "description": "Student's face was absent from the camera."
            }
        ]
    },
    {
        "session_id": "HIGH_001",
        "student": "Demo Student 3",
        "integrity_score": 30,
        "risk_level": "High",
        "events": [
            {
                "event_type": "multiple_faces",
                "duration_seconds": 20,
                "description": "Multiple faces detected."
            },
            {
                "event_type": "looking_away",
                "duration_seconds": 15,
                "description": "Prolonged looking away detected."
            },
            {
                "event_type": "face_absent",
                "duration_seconds": 30,
                "description": "Student's face was absent for an extended period."
            }
        ]
    }
]

def main():
    for session in test_sessions:
        print("\n" + "=" * 65)
        print(f"GENERATING {session['risk_level'].upper()} RISK REPORT")
        print("=" * 65)

        try:
            report = generate_integrity_report(session)
            save_report(session, report)

            print("\nReport saved successfully in SQLite!")
            print(report)
        except Exception as error:
            print(f"Report generation failed: {error}")


if __name__ == "__main__":
    main()