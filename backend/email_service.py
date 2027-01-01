import os
import smtplib

from pathlib import Path
from email.message import EmailMessage
from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().parent / ".env"
load_dotenv(ENV_FILE, encoding="utf-8-sig")


class EmailDeliveryError(RuntimeError):
    pass


def send_otp_email(receiver_email: str, otp: str):
    sender_email = os.getenv("SMTP_EMAIL")
    app_password = os.getenv("SMTP_APP_PASSWORD")

    if not sender_email or not app_password:
        raise RuntimeError("SMTP configuration is missing.")

    message = EmailMessage()
    message["Subject"] = "ExamGuard - Email Verification OTP"
    message["From"] = sender_email
    message["To"] = receiver_email

    message.set_content(f"""
Hello,

Welcome to ExamGuard!

Your email verification OTP is: {otp}

This OTP is valid for 2 minutes.

Please do not share this OTP with anyone.

If you did not request this verification, please ignore this email.

Regards,
ExamGuard Team
""")

    password = app_password.replace(" ", "")
    server = None
    try:
        server = smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20)
        server.login(sender_email, password)
    except smtplib.SMTPAuthenticationError as error:
        raise EmailDeliveryError(
            "Gmail rejected SMTP credentials. Update SMTP_APP_PASSWORD with a valid Google App Password."
        ) from error
    except (OSError, smtplib.SMTPServerDisconnected):
        if server is not None:
            server.close()

        server = smtplib.SMTP("smtp.gmail.com", 587, timeout=20)
        try:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(sender_email, password)
        except (OSError, smtplib.SMTPException) as error:
            server.close()
            raise EmailDeliveryError(
                "Gmail closed SMTP authentication on ports 465 and 587. "
                "Check SMTP_EMAIL and update SMTP_APP_PASSWORD with a valid Google App Password."
            ) from error

    with server:
        server.send_message(message)

    return True