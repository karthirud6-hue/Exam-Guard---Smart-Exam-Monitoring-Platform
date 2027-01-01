
import os
from pathlib import Path
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from jose import jwt, JWTError

ENV_FILE = Path(__file__).resolve().parent / ".env"
load_dotenv(ENV_FILE, encoding="utf-8-sig")

SECRET_KEY = os.getenv("SECRET_KEY")
ALGORITHM = "HS256"
# Long enough to cover the longest exam: monitoring calls made after the
# token expires are rejected, so a 30-minute token broke longer exams.
ACCESS_TOKEN_EXPIRE_MINUTES = 180


def get_secret_key():
    if not SECRET_KEY:
        raise RuntimeError(
            "SECRET_KEY is missing. Configure it in the backend .env file."
        )
    return SECRET_KEY


def create_access_token(data: dict):
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=ACCESS_TOKEN_EXPIRE_MINUTES
    )
    to_encode.update({"exp": expire})

    return jwt.encode(
        to_encode,
        get_secret_key(),
        algorithm=ALGORITHM
    )


def verify_access_token(token: str):
    try:
        payload = jwt.decode(
            token,
            get_secret_key(),
            algorithms=[ALGORITHM]
        )
        return payload
    except (JWTError, RuntimeError):
        return None