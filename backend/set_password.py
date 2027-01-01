"""
Change the password of an existing ExamGuard account.

    venv\\Scripts\\python set_password.py --username admin        (Windows)
    venv/bin/python set_password.py --username admin              (server)

The new password is asked for twice and never shown or logged. It must be
at least 10 characters with a letter and a digit (same rule as
create_account.py). Run it where the database is: it uses
EXAMGUARD_DB_PATH if set, otherwise backend/examguard.db.
(For scripts: --password-stdin reads the password from standard input.)

Already-open logins stay signed in until their token expires; new logins
need the new password.
"""
import argparse
import getpass
import sys

from auth import hash_password
from create_account import strong
from database import get_db_connection


def main():
    parser = argparse.ArgumentParser(description="Change an ExamGuard account's password")
    parser.add_argument("--username", required=True)
    parser.add_argument("--password-stdin", action="store_true",
                        help="Read the new password from standard input")
    args = parser.parse_args()

    conn = get_db_connection()
    try:
        user = conn.execute(
            "SELECT id, username, role FROM users WHERE lower(username) = lower(?)",
            (args.username.strip(),)
        ).fetchone()
        if user is None:
            sys.exit(f"No account named '{args.username}'.")

        print(f"Changing the password of {user['role']} account '{user['username']}'.")
        if args.password_stdin:
            password = sys.stdin.readline().rstrip("\r\n")
        else:
            password = getpass.getpass("New password: ")
            if password != getpass.getpass("Repeat new password: "):
                sys.exit("The passwords do not match. Nothing was changed.")
        if not strong(password):
            sys.exit("Password too weak: use at least 10 characters with a letter "
                     "and a digit. Nothing was changed.")

        conn.execute(
            "UPDATE users SET password = ? WHERE id = ?",
            (hash_password(password), user["id"])
        )
        conn.commit()
    finally:
        conn.close()

    print(f"Password changed for '{user['username']}'.")


if __name__ == "__main__":
    main()
