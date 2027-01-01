
import asyncio
import logging
import os
import sqlite3
from contextlib import asynccontextmanager, suppress

from fastapi.middleware.cors import CORSMiddleware
from fastapi import FastAPI, Depends, HTTPException

from auth import router as auth_router
from dependencies import require_role
from face_ws import router as face_ws_router
from monitoring import router as monitoring_router
from exams import router as exams_router
from slowapi.errors import RateLimitExceeded
from slowapi import _rate_limit_exceeded_handler
from rate_limiter import limiter
from integrity_api import router as integrity_router
from reports.evidence import (
    purge_expired_evidence,
    router as evidence_router
)
from reports.api import router as reports_router
from analytics import router as analytics_router
from exam_store import router as exam_store_router
from kyc import router as kyc_router

logger = logging.getLogger(__name__)


async def evidence_retention_worker():
    while True:
        try:
            await asyncio.to_thread(purge_expired_evidence)
        except (HTTPException, OSError, sqlite3.Error):
            logger.exception("Expired screenshot evidence cleanup failed")
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(app):
    cleanup_task = asyncio.create_task(evidence_retention_worker())
    try:
        yield
    finally:
        cleanup_task.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup_task


app = FastAPI(
    title="ExamGuard Authentication API",
    description="JWT Authentication and Role-Based Authorization",
    version="1.0",
    lifespan=lifespan
)

# Configure rate limiting
app.state.limiter = limiter

app.add_exception_handler(
    RateLimitExceeded,
    _rate_limit_exceeded_handler
)

# Websites allowed to call the API from a browser. The local dev servers are
# always allowed; if the pages are served from another domain, add it
# in .env, e.g. EXAMGUARD_ALLOWED_ORIGINS=https://exams.example.com
# (Not needed when pages and API share one domain.)
ALLOWED_ORIGINS = [
    "http://127.0.0.1:5500",
    "http://localhost:5500",
    "http://127.0.0.1:5501",
    "http://localhost:5501",
] + [
    origin.strip().rstrip("/")
    for origin in os.getenv("EXAMGUARD_ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Connect authentication routes
app.include_router(auth_router)

# Connect examination routes (B1: exams stored in the database)
app.include_router(exams_router)

# Connect monitoring API routes (consent, sessions, events, alerts)
app.include_router(monitoring_router)

app.include_router(integrity_router)

# Connect evidence management routes
app.include_router(evidence_router)

app.include_router(reports_router)

# Connect analytics routes
app.include_router(analytics_router)

# Per-user exam catalogue and results (filled into the browser by data-sync.js)
app.include_router(exam_store_router)

# Identity verification (KYC), liveness and the pre-exam face check
app.include_router(kyc_router)

# Connect face monitoring WebSocket route (OpenCV Haar Cascade)
app.include_router(face_ws_router)


# Admin protected route
@app.get("/admin/dashboard")
def admin_dashboard(
    user=Depends(require_role("admin"))
):
    return {
        "message": "Welcome to Admin Dashboard",
        "user": user["username"],
        "full_name": user.get("full_name"),
        "role": user["role"]
    }


# Examiner protected route
@app.get("/examiner/dashboard")
def examiner_dashboard(
    user=Depends(require_role("examiner"))
):
    return {
        "message": "Welcome to Examiner Dashboard",
        "user": user["username"],
        "full_name": user.get("full_name"),
        "role": user["role"]
    }


# Student protected route
@app.get("/student/dashboard")
def student_dashboard(
    user=Depends(require_role("student"))
):
    return {
        "message": "Welcome to Student Dashboard",
        "user": user["username"],
        "full_name": user.get("full_name"),
        "role": user["role"]
    }


@app.get("/")
def home():
    return {
        "message": "ExamGuard Authentication Backend is Running!"
    }
