from conftest import auth


def test_score_then_generate_integrity_report(
    client, tokens, new_session, monkeypatch
):
    session_id = new_session()

    generated_from = {}

    def generate_report(session_data):
        generated_from.update(session_data)
        return "Recorded signals require human review."

    monkeypatch.setattr(
        "reports.api.generate_integrity_report",
        generate_report
    )
    monkeypatch.setattr("reports.api.save_report", lambda *_: None)

    score = client.post(
        f"/integrity/sessions/{session_id}/calculate",
        headers=auth(tokens["examiner"])
    )
    assert score.status_code == 200
    assert isinstance(score.json()["integrity_score"], (int, float))
    assert score.json()["face_present"] is None
    assert score.json()["face_presence_ratio"] is None

    report = client.post(
        f"/reports/generate-from-session/{session_id}",
        headers=auth(tokens["examiner"])
    )
    assert report.status_code == 200
    assert report.json()["report"] == "Recorded signals require human review."
    assert generated_from["face_present"] is None
    assert generated_from["face_presence_ratio"] is None
