"""
Create an admin or examiner account safely.

Students register themselves on the website. Admins and examiners are
created here, from the command line:

    venv/bin/python create_account.py --role admin --username admin \
        --name "Jane Admin" --email admin@example.com

The password is asked for twice and never shown. It must be at least
10 characters with a letter and a digit. (For scripts: --password-stdin
reads it from standard input instead.)

Do NOT use create_test_users.py on a public server: its passwords are public.
"""
import argparse
import getpass
import re
import sys

from database import get_db_connection
from auth import hash_password


def strong(password: str) -> bool:
    return (len(password) >= 10
            and re.search(r"[A-Za-z]", password) is not None
            and re.search(r"\d", password) is not None)


def main():
    parser = argparse.ArgumentParser(description="Create an ExamGuard admin or examiner account")
    parser.add_argument("--role", required=True, choices=["admin", "examiner"])
    parser.add_argument("--username", required=True)
    parser.add_argument("--name", required=True, help="Full name, shown in the dashboard greeting")
    parser.add_argument("--email", default=None)
    parser.add_argument("--password-stdin", action="store_true",
                        help="Read the password from standard input")
    args = parser.parse_args()

    username = args.username.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.@-]{3,64}", username):
        sys.exit("Username: 3-64 letters, digits or _ . @ -")

    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Repeat password: "):
            sys.exit("The passwords do not match.")
    if not strong(password):
        sys.exit("Password too weak: use at least 10 characters with a letter and a digit.")

    conn = get_db_connection()
    try:
        taken = conn.execute(
            "SELECT 1 FROM users WHERE lower(username) = lower(?) "
            "OR (? IS NOT NULL AND lower(email) = lower(?))",
            (username, args.email, args.email)
        ).fetchone()
        if taken:
            sys.exit("An account with that username or email already exists.")
        conn.execute(
            """
            INSERT INTO users (username, full_name, email, password, role, is_verified)
            VALUES (?, ?, ?, ?, ?, 1)
            """,
            (username, args.name.strip(), args.email, hash_password(password), args.role)
        )
        conn.commit()
    finally:
        conn.close()
    print(f"Created {args.role} account '{username}'.")


if __name__ == "__main__":
    main()
