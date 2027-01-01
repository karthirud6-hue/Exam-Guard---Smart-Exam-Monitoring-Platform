from reports.report_storage import save_report, get_all_reports

session_data = {
    "session_id": "STORAGE_TEST_001",
    "student": "Demo Student",
    "integrity_score": 85,
    "risk_level": "Low"
}

sample_report = """
ExamGuard AI Integrity Report

Integrity Score: 85
Risk Level: Low

The session has a low risk classification.
Examiner review is recommended for the recorded events.
"""

# Save report
save_report(session_data, sample_report)

print("Report saved successfully!")

# Retrieve reports
reports = get_all_reports()

print("\nStored Reports:")

for report in reports:
    print("Session ID:", report["session_id"])
    print("Risk Level:", report["risk_level"])
    print("Integrity Score:", report["integrity_score"])
    print("-" * 40)