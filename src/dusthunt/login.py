#!/usr/bin/env python3
"""Log in to your Roborock account (the same account as in the Roborock app).

Run:  dusthunt-login you@example.com

Roborock e-mails you a one-time code. On macOS you type it into a small dialog; on other
systems in the terminal. The login is stored in ~/.roborock (delete that file to log out).
"""

import asyncio
import getpass
import subprocess
import sys

from roborock.cli import ConnectionCache, RoborockContext
from roborock.web_api import RoborockApiClient

DIALOG = (
    'text returned of (display dialog "Roborock has sent a code to your e-mail. Enter it here:" '
    'default answer "" with title "Roborock login" buttons {"Cancel", "Log in"} '
    'default button "Log in" cancel button "Cancel" giving up after 600)'
)


def ask_code() -> str:
    if sys.platform == "darwin":
        r = subprocess.run(["osascript", "-e", DIALOG], capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else ""
    return getpass.getpass("Code from the e-mail: ").strip()


async def main(email: str) -> None:
    client = RoborockApiClient(email)
    await client.request_code()
    print(f"Code sent to {email}. Waiting for you to enter it...", flush=True)
    code = ask_code()
    if not code:
        raise SystemExit("No code entered (cancelled or timed out).")
    user_data = await client.code_login(code)
    RoborockContext().update(ConnectionCache(user_data=user_data, email=email))
    print("Logged in. The login is stored in ~/.roborock.")


def run() -> None:
    email = sys.argv[1] if len(sys.argv) > 1 else input("Roborock account e-mail: ").strip()
    asyncio.run(main(email))


if __name__ == "__main__":
    run()
