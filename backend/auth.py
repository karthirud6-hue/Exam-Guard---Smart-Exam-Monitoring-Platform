
import os
import re
import secrets
import logging

from pathlib import Path
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from passlib.context import CryptContext

from google.oauth2 import id_token
from google.auth.transport import requests as google_requests

from database import get_db_connection
from security import create_access_token
from email_service import EmailDeliveryError, send_otp_email
from rate_limiter import limiter
from typing import Literal

# Load configuration from backend/.env
ENV_FILE = Path(__file__).resolve().parent / ".env"
load_dotenv(ENV_FILE, encoding="utf-8-sig")

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")

router = APIRouter(prefix="/auth", tags=["Authentication"])

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

MAX_FAILED_ATTEMPTS = 3
LOCKOUT_DURATION = timedelta(hours=1)

OTP_LENGTH = 6
OTP_VALIDITY = timedelta(minutes=2)
OTP_RESEND_COOLDOWN = timedelta(seconds=60)
MAX_OTP_ATTEMPTS = 5

logger = logging.getLogger(__name__)


# ---------------- REQUEST MODELS ----------------

class LoginRequest(BaseModel):
    username: str | None = None
    email: str | None = None
    password: str
    role: Literal["student", "examiner", "admin"]


class StudentRegistrationRequest(BaseModel):
    full_name: str
    email: str
    phone_number: str
    password: str
    confirm_password: str


class VerifyEmailRequest(BaseModel):
    email: str
    otp: str


class ResendOTPRequest(BaseModel):
    email: str


class GoogleLoginRequest(BaseModel):
    credential: str
    role: Literal["student", "examiner", "admin"]


# ---------------- HELPER FUNCTIONS ----------------

def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate_email(email: str):
    pattern = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"

    if not re.match(pattern, email):
        raise HTTPException(status_code=400, detail="Invalid email address")


def hash_password(password: str) -> str:
    if len(password.encode("utf-8")) > 72:
        raise HTTPException(
            status_code=400,
            detail="Password is too long"
        )

    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return pwd_context.verify(plain_password, hashed_password)
    except (ValueError, TypeError):
        return False


def generate_otp() -> str:
    return "".join(
        secrets.choice("0123456789")
        for _ in range(OTP_LENGTH)
    )


def allow_otp_resend(email: str) -> None:
    conn = get_db_connection()
    try:
        retry_at = (
            datetime.now(timezone.utc)
            - OTP_RESEND_COOLDOWN
            - timedelta(seconds=1)
        )
        conn.execute(
            "UPDATE email_otps SET last_sent_at = ? WHERE email = ?",
            (retry_at.isoformat(), email)
        )
        conn.commit()
    finally:
        conn.close()


def hash_otp(otp: str) -> str:
    return pwd_context.hash(otp)


def parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)

    return parsed


def create_user_token(db_user):
    return create_access_token({
        "sub": str(db_user["id"]),
        "username": db_user["username"] or db_user["email"],
        "email": db_user["email"],
        "role": db_user["role"]
    })


# ---------------- STUDENT REGISTRATION ----------------

@router.post("/register")
@limiter.limit("5/minute")
def register(request: Request, user: StudentRegistrationRequest):

    email = normalize_email(user.email)
    validate_email(email)

    full_name = user.full_name.strip()
    phone_number = user.phone_number.strip()

    if not full_name:
        raise HTTPException(status_code=400, detail="Name is required")

    if not phone_number:
        raise HTTPException(status_code=400, detail="Phone number is required")

    if user.password != user.confirm_password:
        raise HTTPException(
            status_code=400,
            detail="Passwords do not match"
        )

    password_hash = hash_password(user.password)

    otp = generate_otp()
    otp_hash = hash_otp(otp)

    now = datetime.now(timezone.utc)

    conn = get_db_connection()

    try:
        existing_user = conn.execute(
            "SELECT id, is_verified FROM users WHERE LOWER(email) = ?",
            (email,)
        ).fetchone()

        if existing_user:
            detail = "An account with this email already exists"
            if not existing_user["is_verified"]:
                detail = (
                    "An unverified account already exists. "
                    "Please verify your email or resend the OTP."
                )
            raise HTTPException(
                status_code=409,
                detail=detail
            )

        # Using email as username also supports the original
        # database schema where username may be NOT NULL.
        conn.execute(
            """
            INSERT INTO users
                (username, full_name, email, phone_number,
                 password, role, is_verified)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                email,
                full_name,
                email,
                phone_number,
                password_hash,
                "student",
                0
            )
        )

        conn.execute(
            """
            INSERT INTO email_otps
                (email, otp_hash, expires_at, attempts, last_sent_at)
            VALUES (?, ?, ?, 0, ?)
            """,
            (
                email,
                otp_hash,
                (now + OTP_VALIDITY).isoformat(),
                now.isoformat()
            )
        )

        conn.commit()

    except HTTPException:
        raise

    except Exception:
        conn.rollback()
        raise HTTPException(
            status_code=500,
            detail="Registration could not be completed"
        )

    finally:
        conn.close()

    # Send email after the account and OTP have been saved.
    try:
        send_otp_email(email, otp)
    except Exception as error:
        logger.exception("Failed to send registration OTP email")
        allow_otp_resend(email)
        raise HTTPException(
            status_code=503,
            detail=(
                str(error) if isinstance(error, EmailDeliveryError)
                else "Account created, but OTP email could not be sent. Please try resending."
            )
        )

    return {
        "message": "Registration successful. Verify your email using the OTP.",
        "email": email,
        "is_verified": False
    }


# ---------------- EMAIL VERIFICATION ----------------

@router.post("/verify-email")
@limiter.limit("10/minute")
def verify_email(request: Request, data: VerifyEmailRequest):

    email = normalize_email(data.email)

    if not re.fullmatch(r"\d{6}", data.otp):
        raise HTTPException(status_code=400, detail="Invalid OTP format")

    conn = get_db_connection()

    try:
        user = conn.execute(
            "SELECT id, is_verified FROM users WHERE LOWER(email) = ?",
            (email,)
        ).fetchone()

        if not user:
            raise HTTPException(status_code=404, detail="Account not found")

        if user["is_verified"]:
            return {"message": "Email is already verified"}

        otp_record = conn.execute(
            "SELECT * FROM email_otps WHERE email = ?",
            (email,)
        ).fetchone()

        if not otp_record:
            raise HTTPException(
                status_code=400,
                detail="OTP not found. Please request a new OTP."
            )

        if otp_record["attempts"] >= MAX_OTP_ATTEMPTS:
            raise HTTPException(
                status_code=403,
                detail="Maximum OTP attempts exceeded. Request a new OTP."
            )

        if parse_datetime(otp_record["expires_at"]) < datetime.now(timezone.utc):
            raise HTTPException(
                status_code=400,
                detail="OTP has expired. Request a new OTP."
            )

        if not verify_password(data.otp, otp_record["otp_hash"]):
            conn.execute(
                """
                UPDATE email_otps
                SET attempts = attempts + 1
                WHERE email = ?
                """,
                (email,)
            )
            conn.commit()

            raise HTTPException(status_code=400, detail="Incorrect OTP")

        conn.execute(
            "UPDATE users SET is_verified = 1 WHERE id = ?",
            (user["id"],)
        )

        conn.execute(
            "DELETE FROM email_otps WHERE email = ?",
            (email,)
        )

        conn.commit()

        return {"message": "Email verified successfully"}

    finally:
        conn.close()


# ---------------- RESEND OTP ----------------

@router.post("/resend-otp")
@limiter.limit("5/minute")
def resend_otp(request: Request, data: ResendOTPRequest):

    email = normalize_email(data.email)
    now = datetime.now(timezone.utc)

    conn = get_db_connection()

    try:
        user = conn.execute(
            "SELECT id, is_verified FROM users WHERE LOWER(email) = ?",
            (email,)
        ).fetchone()

        if not user:
            raise HTTPException(status_code=404, detail="Account not found")

        if user["is_verified"]:
            raise HTTPException(
                status_code=400,
                detail="Email is already verified"
            )

        previous_otp = conn.execute(
            "SELECT * FROM email_otps WHERE email = ?",
            (email,)
        ).fetchone()

        if previous_otp:
            last_sent = parse_datetime(previous_otp["last_sent_at"])

            if now - last_sent < OTP_RESEND_COOLDOWN:
                raise HTTPException(
                    status_code=429,
                    detail="Please wait before requesting another OTP"
                )

        otp = generate_otp()
        otp_hash = hash_otp(otp)

        conn.execute(
            """
            INSERT INTO email_otps
                (email, otp_hash, expires_at, attempts, last_sent_at)
            VALUES (?, ?, ?, 0, ?)
            ON CONFLICT(email)
            DO UPDATE SET
                otp_hash = excluded.otp_hash,
                expires_at = excluded.expires_at,
                attempts = 0,
                last_sent_at = excluded.last_sent_at
            """,
            (
                email,
                otp_hash,
                (now + OTP_VALIDITY).isoformat(),
                now.isoformat()
            )
        )

        conn.commit()

    finally:
        conn.close()

    try:
        send_otp_email(email, otp)
    except Exception as error:
        logger.exception("Failed to resend OTP email")
        allow_otp_resend(email)
        raise HTTPException(
            status_code=503,
            detail=(
                str(error) if isinstance(error, EmailDeliveryError)
                else "OTP email could not be sent. Please try again later."
            )
        )

    return {"message": "A new OTP has been sent"}


# ---------------- USERNAME / EMAIL LOGIN ----------------

@router.post("/login")
@limiter.limit("5/minute")
def login(request: Request, user: LoginRequest):

    username = user.username.strip() if user.username else None
    email = normalize_email(user.email) if user.email else None

    if not username and not email:
        raise HTTPException(
            status_code=400,
            detail="Username or email is required"
        )

    if username and email and username.lower() != email:
        raise HTTPException(
            status_code=400,
            detail="Provide either username or email, not conflicting values"
        )

    identifier = email or username
    now = datetime.now(timezone.utc)

    conn = get_db_connection()

    try:
        if email:
            db_user = conn.execute(
                """
                SELECT * FROM users
                WHERE LOWER(email) = ?
                """,
                (email,)
            ).fetchone()
        else:
            db_user = conn.execute(
                "SELECT * FROM users WHERE username = ?",
                (username,)
            ).fetchone()

        attempts = conn.execute(
            "SELECT * FROM login_attempts WHERE identifier = ?",
            (identifier,)
        ).fetchone()

        failed_attempts = attempts["failed_attempts"] if attempts else 0

        if attempts and attempts["locked_until"]:
            locked_until = parse_datetime(attempts["locked_until"])

            if locked_until > now:
                remaining = locked_until - now
                minutes = max(1, int(remaining.total_seconds() / 60))

                raise HTTPException(
                    status_code=403,
                    detail=f"Account locked. Try again after approximately {minutes} minutes."
                )

            # Previous lockout has expired.
            failed_attempts = 0

        password_valid = (
            db_user is not None
            and verify_password(user.password, db_user["password"])
        )

        if not password_valid:
            failed_attempts += 1

            locked_until = (
                (now + LOCKOUT_DURATION).isoformat()
                if failed_attempts >= MAX_FAILED_ATTEMPTS
                else None
            )

            conn.execute(
                """
                INSERT INTO login_attempts
                    (identifier, failed_attempts, locked_until, last_attempt)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(identifier)
                DO UPDATE SET
                    failed_attempts = excluded.failed_attempts,
                    locked_until = excluded.locked_until,
                    last_attempt = excluded.last_attempt
                """,
                (
                    identifier,
                    failed_attempts,
                    locked_until,
                    now.isoformat()
                )
            )

            conn.commit()

            if failed_attempts >= MAX_FAILED_ATTEMPTS:
                raise HTTPException(
                    status_code=403,
                    detail="Too many failed attempts. Account locked for one hour."
                )

            raise HTTPException(
                status_code=401,
                detail=f"Invalid username/email or password. {MAX_FAILED_ATTEMPTS - failed_attempts} attempts remaining."
            )

        # Require OTP verification for email-registered student accounts.
        if db_user["role"] == "student" and db_user["email"] and not db_user["is_verified"]:
            raise HTTPException(
                status_code=403,
                detail="Please verify your email before logging in"
            )
                # Verify that the selected role matches the registered account.
        if user.role != db_user["role"]:
            raise HTTPException(
                status_code=403,
                detail="Selected role does not match this account."
            )
        conn.execute(
            """
            UPDATE login_attempts
            SET failed_attempts = 0,
                locked_until = NULL,
                last_attempt = ?
            WHERE identifier = ?
            """,
            (now.isoformat(), identifier)
        )

        conn.commit()

        return {
            "access_token": create_user_token(db_user),
            "token_type": "bearer",
            "role": db_user["role"]
        }

    finally:
        conn.close()


# ---------------- GOOGLE LOGIN ----------------

@router.post("/google")
@limiter.limit("10/minute")
def google_login(request: Request, data: GoogleLoginRequest):

    if not GOOGLE_CLIENT_ID:
        raise HTTPException(
            status_code=503,
            detail="Google login is not configured on the server"
        )

    try:
        google_user = id_token.verify_oauth2_token(
            data.credential,
            google_requests.Request(),
            GOOGLE_CLIENT_ID
        )

    except Exception:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired Google authentication"
        )

    google_email = google_user.get("email")

    if not google_email or google_user.get("email_verified") is not True:
        raise HTTPException(
            status_code=403,
            detail="A verified Google email address is required"
        )

    email = normalize_email(google_email)

    conn = get_db_connection()

    try:
        db_user = conn.execute(
            """
            SELECT * FROM users
            WHERE LOWER(email) = ?
            """,
            (email,)
        ).fetchone()

        # Option A: existing users only. Never create accounts here.
        if not db_user:
            raise HTTPException(
                status_code=403,
                detail="No ExamGuard account exists for this Google email. Register first."
            )
                # Verify that the selected role matches the registered account.
        if data.role != db_user["role"]:
            raise HTTPException(
                status_code=403,
                detail="Selected role does not match this account."
            )
        # Google has independently verified this email.
        # Allow Google Sign-In to complete email verification
        # for an existing ExamGuard account.
        if not db_user["is_verified"]:
            conn.execute(
                """
                UPDATE users
                SET is_verified = 1
                WHERE id = ?
                """,
                (db_user["id"],)
            )
            conn.commit()

            # Fetch the updated user record.
            db_user = conn.execute(
                "SELECT * FROM users WHERE id = ?",
                (db_user["id"],)
            ).fetchone()

        return {
            "access_token": create_user_token(db_user),
            "token_type": "bearer",
            "role": db_user["role"]
        }

    finally:
        conn.close()