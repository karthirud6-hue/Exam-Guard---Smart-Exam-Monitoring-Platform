from database import get_db_connection
from passlib.context import CryptContext

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

users = [
    ("admin", "Admin User", "admin@examguard.test", "Admin@123", "admin"),
    ("examiner", "Examiner User", "examiner@examguard.test", "Examiner@123", "examiner"),
    ("student", "Student User", "student@examguard.test", "Student@123", "student")
]

conn = get_db_connection()

for username, full_name, email, password, role in users:
    hashed_password = pwd_context.hash(password)

    conn.execute(
        """
        INSERT OR IGNORE INTO users
        (username, full_name, email, password, role, is_verified)
        VALUES (?, ?, ?, ?, ?, 1)
        """,
        (username, full_name, email, hashed_password, role)
    )

conn.commit()
conn.close()

print("Test users created successfully!")