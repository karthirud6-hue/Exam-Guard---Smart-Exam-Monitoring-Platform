import auth as auth_module
import email_service
import smtplib
import pytest


@pytest.fixture(autouse=True)
def fake_smtp_settings(monkeypatch):
    """Keep these tests independent of a developer's real backend/.env."""
    monkeypatch.setenv("SMTP_EMAIL", "sender@example.test")
    monkeypatch.setenv("SMTP_APP_PASSWORD", "test-app-password")


def test_registration_email_failure_allows_immediate_resend(client, monkeypatch):
    email = "otp-retry@example.test"
    send_attempts = []

    def fail_once_then_send(receiver_email, otp):
        send_attempts.append(receiver_email)
        if len(send_attempts) == 1:
            raise OSError("SMTP unavailable")

    monkeypatch.setattr(auth_module, "send_otp_email", fail_once_then_send)

    registration = client.post(
        "/auth/register",
        json={
            "full_name": "OTP Retry",
            "email": email,
            "phone_number": "5551234567",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )

    assert registration.status_code == 503
    assert "Account created" in registration.json()["detail"]

    duplicate_registration = client.post(
        "/auth/register",
        json={
            "full_name": "OTP Retry",
            "email": email,
            "phone_number": "5551234567",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    assert duplicate_registration.status_code == 409
    assert "unverified account" in duplicate_registration.json()["detail"]

    resend = client.post("/auth/resend-otp", json={"email": email})

    assert resend.status_code == 200
    assert send_attempts == [email, email]


def test_email_send_falls_back_to_starttls_after_ssl_disconnect(monkeypatch):
    events = []

    class DisconnectedSSL:
        def __init__(self, host, port, timeout):
            events.append(("ssl", host, port, timeout))

        def login(self, sender, password):
            raise smtplib.SMTPServerDisconnected("connection closed")

        def close(self):
            events.append(("ssl_close",))

    class StartTLSServer:
        def __init__(self, host, port, timeout):
            events.append(("starttls", host, port, timeout))

        def ehlo(self):
            events.append(("ehlo",))

        def starttls(self):
            events.append(("tls",))

        def login(self, sender, password):
            events.append(("login",))

        def send_message(self, message):
            events.append(("send", message["To"]))

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

    monkeypatch.setattr(email_service.smtplib, "SMTP_SSL", DisconnectedSSL)
    monkeypatch.setattr(email_service.smtplib, "SMTP", StartTLSServer)

    assert email_service.send_otp_email("student@example.test", "123456")
    assert ("starttls", "smtp.gmail.com", 587, 20) in events
    assert ("send", "student@example.test") in events


def test_email_auth_failure_explains_required_gmail_app_password(monkeypatch):
    class DisconnectedSSL:
        def __init__(self, host, port, timeout):
            pass

        def login(self, sender, password):
            raise smtplib.SMTPServerDisconnected("connection closed")

        def close(self):
            pass

    class DisconnectedStartTLS:
        def __init__(self, host, port, timeout):
            pass

        def ehlo(self):
            pass

        def starttls(self):
            pass

        def login(self, sender, password):
            raise smtplib.SMTPServerDisconnected("connection closed")

        def close(self):
            pass

    monkeypatch.setattr(email_service.smtplib, "SMTP_SSL", DisconnectedSSL)
    monkeypatch.setattr(email_service.smtplib, "SMTP", DisconnectedStartTLS)

    with pytest.raises(email_service.EmailDeliveryError, match="Google App Password"):
        email_service.send_otp_email("student@example.test", "123456")
