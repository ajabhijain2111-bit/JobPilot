"""A single private, owner-approved initial application by email. No scheduled sends."""

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from email.message import EmailMessage
from email.policy import SMTP
from pathlib import Path

import requests

from . import core, gmail, handoff, resumes

ADDRESS = re.compile(r"[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
BLOCKED = re.compile(
    r"(?:no-?reply|abuse|privacy|report|fraud|security|support|help|legal|compliance|payments?|billing)(?:[.+_-]|@)",
    re.IGNORECASE,
)


def suggested_route(job):
    """Only suggest explicit directions from the direct employer board, never a lead."""
    if not job.url or job.source.split("/")[0] not in {"greenhouse", "lever", "ashby"}:
        return "", ""
    candidates = []
    for sentence in re.split(r"[\r\n]+|(?<=[.!?])\s+", job.description):
        matches = ADDRESS.findall(sentence)
        if len(matches) != 1 or len(sentence) > 450 or BLOCKED.match(matches[0]):
            continue
        if re.search(
            r"do not|don't|fraud|report|scam|complaint|not accept|privacy|accommodation",
            sentence,
            re.IGNORECASE,
        ):
            continue
        if re.search(
            r"\b(?:apply (?:by|via) (?:e-?mail|sending)|(?:email|send|submit) (?:your |a )?(?:cv|resume|résumé|application))\b",
            sentence,
            re.IGNORECASE,
        ):
            candidates.append((matches[0], sentence.strip()))
    return candidates[0] if len(candidates) == 1 else ("", "")


@dataclass(frozen=True)
class Email:
    job: int
    previous: int
    projects: tuple[str, ...]
    listing: str
    sender: str
    recipient: str
    instructions: str
    subject: str
    body: str
    attachment: bytes

    @property
    def file_hash(self):
        return hashlib.sha256(self.attachment).hexdigest()

    @property
    def digest(self):
        fields = {**vars(self), "attachment": self.file_hash}
        return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()

    def message(self):
        msg = EmailMessage(policy=SMTP)
        msg["From"] = self.sender
        msg["To"] = self.recipient
        msg["Subject"] = self.subject
        msg.set_content(self.body)
        msg.add_attachment(
            self.attachment,
            maintype="application",
            subtype="pdf",
            filename="Resume.pdf",
        )
        return msg


def preview(db, job_id, keys, recipient, instructions, subject, body):
    job = core.jobs(db)[job_id]
    profile = resumes.load()
    previous = handoff.latest(db, job_id)
    return Email(
        job_id,
        previous["id"] if previous else 0,
        tuple(keys),
        job.model_dump_json(),
        profile.email.strip().casefold(),
        recipient.strip(),
        instructions.strip(),
        subject.strip(),
        body.strip(),
        resumes.pdf(list(resumes.rows(profile, job, list(keys)))),
    )


def validate(db, email):
    job = core.jobs(db)[email.job]
    if job.paid != "yes" or job.part_time != "yes":
        raise ValueError("Confirm pay and part-time availability in Listings.")
    if (
        job.mode.casefold() != "remote"
        or job.remote_allowed != "yes"
        or "india" not in core.tags(job.location)
        or job.role.casefold() != "internship"
    ):
        raise ValueError(
            "Only confirmed remote internships open to applicants in India qualify."
        )
    _, state = core.current_kit(db, email.job)
    if core.submitted(db, email.job) or core.prior_application(db, email.job):
        raise ValueError("Check the prior submission or related application.")
    previous = handoff.latest(db, email.job)
    if previous and previous["phase"] not in ("not sent", "invalidated"):
        raise ValueError("Resolve or withdraw the existing handoff first.")
    if (
        not ADDRESS.fullmatch(email.sender)
        or not ADDRESS.fullmatch(email.recipient)
        or email.recipient.casefold() == email.sender
        or BLOCKED.match(email.recipient)
    ):
        raise ValueError(
            "Enter one employer application address. Administrative and reporting inboxes are excluded."
        )
    quote = email.instructions
    if (
        ADDRESS.findall(quote) != [email.recipient]
        or not re.search(
            r"\b(apply|application[s]?|résumé|resume|cv)\b", quote, re.IGNORECASE
        )
        or re.search(
            r"do not (?:apply|send|email)|report (?:any|fraud)|scam|not accept",
            quote,
            re.IGNORECASE,
        )
    ):
        raise ValueError(
            "Copy the employer's email application instruction including this exact address."
        )
    if (
        not email.subject
        or len(email.subject) > 200
        or re.search(r"[\x00-\x1f]", email.subject)
        or not email.body
        or len(email.body) > 8000
        or re.search(r"\b(TBD|TODO|UNKNOWN)\b|\[.+?\]", email.body, re.IGNORECASE)
    ):
        raise ValueError(
            "Complete the subject and email, removing any unresolved placeholders."
        )
    if state == "needs-input":
        raise ValueError("Resolve outstanding questions in Application first.")


def _credentials(db, sender):
    try:
        creds = gmail.load("applications")
        if gmail.check_owner(db, creds, "applications") != sender:
            raise ValueError()
        return creds
    except Exception:  # noqa: BLE001 - never leak OAuth details
        raise ValueError(
            "Authorize Gmail applications using the address on your resume. Nothing was sent."
        ) from None


def _post(creds, raw):
    with requests.Session() as session:
        session.trust_env = False
        response = session.post(
            gmail.BASE + "messages/send",
            headers={"Authorization": "Bearer " + creds.token},
            json={"raw": base64.urlsafe_b64encode(raw).decode("ascii")},
            timeout=(5, 20),
            allow_redirects=False,
        )
        if response.status_code != 200:
            return None
        return response.json().get("id")


def send_once(db, email, approved_digest):
    """Reserve before the only POST. Timeouts and crashes require manual reconciliation."""
    if Path(db.execute("pragma database_list").fetchone()[2]).name == "sample.sqlite":
        raise ValueError("Email applications are disabled in Demo.")
    if email.digest != approved_digest:
        raise ValueError("Review and approve the exact email and PDF.")
    validate(db, email)
    creds = _credentials(db, email.sender)
    raw = email.message().as_bytes()
    with db:
        db.execute("begin immediate")
        validate(db, email)
        current = preview(
            db,
            email.job,
            email.projects,
            email.recipient,
            email.instructions,
            email.subject,
            email.body,
        )
        if current.digest != approved_digest:
            raise ValueError("Application changed. Review it again.")
        now = core.now().isoformat()
        attempt = db.execute(
            """insert into handoffs(job,digest,phase,created,updated)
        values(?,?,'started',?,?)""",
            (email.job, email.digest, now, now),
        ).lastrowid
        db.execute(
            "insert into email_applications(attempt,recipient,sender,attachment_digest) values(?,?,?,?)",
            (attempt, email.recipient, email.sender, email.file_hash),
        )
        core.record_event(
            db,
            email.job,
            "needs-input",
            f"Email application #{attempt} awaiting Gmail confirmation",
        )
    try:
        ref = _post(creds, raw)
    except Exception:  # noqa: BLE001 - ambiguous provider outcome, no retry
        ref = None
    with db:
        db.execute("begin immediate")
        if not db.execute(
            "select 1 from handoffs where id=? and phase='started'", (attempt,)
        ).fetchone():
            raise ValueError(
                "Check the recorded attempt and Gmail Sent before continuing."
            )
        if not isinstance(ref, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,150}", ref):
            proof = "Gmail delivery unclear. Check Sent before another attempt."
            db.execute(
                "update handoffs set phase='uncertain',proof=?,updated=? where id=?",
                (proof, core.now().isoformat(), attempt),
            )
            core.record_event(db, email.job, "needs-input", proof)
            return None
        db.execute(
            "update email_applications set gmail_id=? where attempt=?", (ref, attempt)
        )
        stamp = core.now().isoformat()
        proof = "Gmail accepted message " + ref
        db.execute(
            "update handoffs set phase='submitted',updated=?,proof=? where id=?",
            (stamp, proof, attempt),
        )
        core.record_event(db, email.job, "submitted", proof)
    return ref
