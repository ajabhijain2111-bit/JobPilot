"""Explicit live adapter. Importing this module never authenticates or polls."""

import argparse
import base64
import json
import re
import time
from email.message import EmailMessage
from email.utils import parseaddr

import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow, WSGITimeoutError
from oauthlib.oauth2 import AccessDeniedError, InvalidClientError, InvalidGrantError

from . import core, mail

PRIVATE = core.ROOT / "private"
WEB_PORT = 8765
WEB_REDIRECT = f"http://127.0.0.1:{WEB_PORT}/"
BASE = "https://gmail.googleapis.com/gmail/v1/users/me/"
SCOPES = {
    "read": ["https://www.googleapis.com/auth/gmail.readonly"],
    "send": [
        "https://www.googleapis.com/auth/gmail.send",
        "openid",
        "https://www.googleapis.com/auth/userinfo.email",
    ],
}
SCOPES["applications"] = list(SCOPES["send"])


def token_path(mode):
    return PRIVATE / f"gmail-{mode}.json"


def write_token(mode, creds):
    path = token_path(mode)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(creds.to_json(), encoding="utf8")
    tmp.chmod(0o600)
    tmp.replace(path)


def get(creds, url, **params):
    for attempt in range(3):
        try:
            response = requests.get(
                url,
                headers={"Authorization": "Bearer " + creds.token},
                params=params,
                timeout=20,
                allow_redirects=False,
            )
            if response.status_code == 200:
                return response.json()
            if response.status_code != 429 and response.status_code < 500:
                break
            delay = int(response.headers.get("Retry-After", "0"))
            if delay > 30:
                break
        except (requests.Timeout, requests.ConnectionError):
            delay = 0
        if attempt < 2:
            time.sleep(max(2**attempt, delay))
    raise RuntimeError("Gmail read unavailable")


def identity(creds, mode):
    if mode == "read":
        address = get(creds, BASE + "profile")["emailAddress"]
    else:
        data = get(creds, "https://openidconnect.googleapis.com/v1/userinfo")
        if data.get("email_verified") is not True:
            raise ValueError("Unverified account")
        address = data["email"]
    if parseaddr(address)[1] != address or not re.fullmatch(
        r"[^@\s,;<>]+@[^@\s,;<>]+", address
    ):
        raise ValueError("Invalid account")
    return address.casefold()


def check_owner(db, creds, mode, setup=False):
    owner = identity(creds, mode)
    if setup and mode == "applications":
        from . import resumes

        if owner != resumes.load().email.casefold():
            raise ValueError("Account mismatch")
    with db:
        db.execute("begin immediate")
        row = db.execute("select owner from mailbox").fetchone()
        if not row and setup and mode in ("read", "applications"):
            db.execute("insert into mailbox values(?)", (owner,))
        elif not row or row[0] != owner:
            raise ValueError("Account mismatch")
    return owner


def oauth_client(mode):
    path = PRIVATE / f"client-{mode}.json"
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(config, dict):
        raise TypeError("Invalid OAuth client")
    web = mode == "applications" and "web" in config
    key = "web" if web else "installed"
    client = config.get(key)
    if (
        not isinstance(client, dict)
        or not client.get("client_id")
        or not client.get("client_secret")
        or client.get("auth_uri")
        not in (
            "https://accounts.google.com/o/oauth2/auth",
            "https://accounts.google.com/o/oauth2/v2/auth",
        )
        or client.get("token_uri") != "https://oauth2.googleapis.com/token"
    ):
        raise ValueError("Invalid Google OAuth client")
    return {key: client}, WEB_PORT if web else 0


class ConsentError(Exception):
    """Only static, user-safe messages may be displayed."""


def permission_error(mode):
    if mode == "applications":
        return ConsentError(
            "Google returned different permissions. Reconnect and select "
            "‘Send email on your behalf’ on Google's consent screen before continuing."
        )
    return ConsentError(
        "Google returned different permissions. Review the requested access."
    )


def authorize(db, mode):
    config, port = oauth_client(mode)
    flow = InstalledAppFlow.from_client_config(config, SCOPES[mode])
    try:
        creds = flow.run_local_server(
            host="127.0.0.1",
            port=port,
            redirect_uri_trailing_slash=True,
            prompt="consent",
            authorization_prompt_message="",
            success_message="Google returned to JobPilot. Close this tab and check JobPilot for the final connection status.",
            timeout_seconds=180,
        )
    except WSGITimeoutError:
        raise TimeoutError from None
    except Warning as exc:
        if hasattr(exc, "new_scope"):
            raise permission_error(mode) from None
        raise
    except AccessDeniedError:
        raise ConsentError(
            "Google denied access. Check the test user and grant the requested permissions."
        ) from None
    except InvalidClientError:
        raise ConsentError(
            "Google rejected the client credentials. Download the current JSON for this OAuth client."
        ) from None
    except InvalidGrantError:
        raise ConsentError(
            "Google rejected the sign-in code. Reconnect using a fresh sign-in tab."
        ) from None
    except requests.RequestException:
        raise ConsentError(
            "Could not reach Google's token server. Check the network and reconnect."
        ) from None
    if not creds.refresh_token:
        raise ConsentError(
            "Google did not grant offline access. Reconnect and complete consent."
        )
    if set(
        creds.granted_scopes if creds.granted_scopes is not None else creds.scopes
    ) != set(SCOPES[mode]):
        raise permission_error(mode)
    try:
        check_owner(db, creds, mode, True)
    except ValueError:
        raise ConsentError(
            "Use the verified Google account matching your resume and existing mailbox."
        ) from None
    except (RuntimeError, requests.RequestException, KeyError):
        raise ConsentError(
            "Could not verify the email address with Google. Reconnect and allow email address access."
        ) from None
    try:
        write_token(mode, creds)
    except OSError:
        raise ConsentError(
            "Could not save authorization locally. Check write access to the private folder."
        ) from None


def load(mode):
    creds = Credentials.from_authorized_user_file(str(token_path(mode)))
    if set(creds.scopes or []) != set(SCOPES[mode]):
        raise ValueError("Check consent")
    if not creds.valid:
        creds.refresh(Request())
        write_token(mode, creds)
    return creds


def sender(db):
    creds = load("send")
    owner = check_owner(db, creds, "send")

    def send(body):
        msg = EmailMessage()
        msg["To"] = owner
        msg["From"] = owner
        msg["Subject"] = "JobPilot | Private application updates"
        msg.set_content(body)
        response = requests.post(
            BASE + "messages/send",
            headers={"Authorization": "Bearer " + creds.token},
            json={"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()},
            allow_redirects=False,
            timeout=20,
        )
        if response.status_code != 200 or not response.json().get("id"):
            raise RuntimeError("Unconfirmed delivery")

    return send


def queries(db):
    terms = set()
    for j in mail.tracked(db).values():
        for term in (j.company, j.title, j.requisition):
            safe = " ".join(re.findall(r"[\w-]+", term))[:100]
            if safe:
                terms.add('"' + safe + '"')
    ordered = sorted(terms)
    for n in range(0, len(ordered), 8):
        yield "newer_than:30d -from:me -in:chats {" + " ".join(ordered[n : n + 8]) + "}"


def sync(db, creds):
    seen = 0

    def process(item):
        nonlocal seen
        mid = item["id"]
        if db.execute("select 1 from inbox where id=?", (mid,)).fetchone():
            return
        data = get(creds, BASE + "messages/" + mid, format="raw")
        if set(data.get("labelIds", [])) & {"SENT", "DRAFT", "SPAM", "TRASH"}:
            return
        raw = base64.urlsafe_b64decode(data["raw"] + "===")
        mail.ingest(db, mid, data["threadId"], raw)
        seen += 1

    for query in queries(db):
        token = None
        while True:
            result = get(
                creds, BASE + "messages", q=query, pageToken=token, maxResults=100
            )
            for item in result.get("messages", []):
                process(item)
            token = result.get("nextPageToken")
            if not token:
                break
    for row in db.execute("select thread from trusted"):
        thread = get(creds, BASE + "threads/" + row[0], format="minimal")
        for item in thread.get("messages", []):
            process(item)
    return seen


def main():
    parser = argparse.ArgumentParser(description="Private workspace Gmail integration")
    parser.add_argument(
        "action",
        choices=[
            "authorize-read",
            "authorize-send",
            "authorize-applications",
            "check",
            "watch",
        ],
    )
    parser.add_argument(
        "--delivery", choices=["local", "email", "digest"], default="local"
    )
    args = parser.parse_args()
    db = core.connect()
    try:
        while True:
            try:
                if args.action.startswith("authorize-"):
                    authorize(db, args.action.split("-")[1])
                    print("Consent saved locally.")
                    return
                read = load("read")
                check_owner(db, read, "read")
                print(f"New messages classified: {sync(db, read)}", flush=True)
                if args.delivery != "local":
                    mail.deliver(db, sender(db), args.delivery == "digest")
            except Exception:  # noqa: BLE001 - do not expose OAuth or provider details
                print(
                    "Gmail unavailable. Check the connection, account and consent files. Review uncertain deliveries in Alerts.",
                    flush=True,
                )
                if args.action != "watch":
                    raise SystemExit(1) from None
            if args.action != "watch":
                return
            time.sleep(900)
    finally:
        db.close()


if __name__ == "__main__":
    main()
