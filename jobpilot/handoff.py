"""Owner-reviewed manual handoffs. No browser automation or transport."""

import hashlib
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from . import core


class Attachment(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str
    size: int = Field(gt=0, le=10_000_000)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def attachment(name, content):
    if re.search(r"[\\/:<>|\x00-\x1f]", name) or Path(name).suffix.lower() not in {
        ".pdf",
        ".docx",
    }:
        raise ValueError("Use a PDF or DOCX filename without a path.")
    return Attachment(
        name=name, size=len(content), sha256=hashlib.sha256(content).hexdigest()
    )


class Packet(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    job: int
    kit: dict
    answers: tuple[tuple[str, str], ...]
    files: tuple[Attachment, ...]

    @property
    def digest(self):
        data = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(data.encode()).hexdigest()

    def check(self):
        questions = set()
        for question, answer in self.answers:
            key = question.strip().casefold()
            if (
                not key
                or key in questions
                or answer.strip().casefold()
                in {"", "?", "unknown", "tbd", "todo", "not sure", "unsure", "pending"}
            ):
                raise ValueError(
                    "Resolve missing, duplicate or uncertain answers before approval."
                )
            questions.add(key)
        if len({f.name.casefold() for f in self.files}) != len(self.files):
            raise ValueError("Choose distinct attachment names.")


def latest(db, job):
    return db.execute(
        "select * from handoffs where job=? order by id desc limit 1", (job,)
    ).fetchone()


def invalidate(db, job, attempt):
    with db:
        db.execute(
            "update handoffs set phase='invalidated',updated=? where job=? and id=? and phase='approved'",
            (core.now().isoformat(), job, attempt),
        )


def validate(db, packet):
    packet.check()
    if core.submitted(db, packet.job):
        raise ValueError("Already submitted.")
    if other := core.prior_application(db, packet.job):
        raise ValueError(
            f"Possible previous application #{other}. Verify distinct requisition IDs before continuing."
        )
    kit, state = core.current_kit(db, packet.job)
    if state in ("needs-input", "untracked", "shortlist") or kit != packet.kit:
        raise ValueError("Resolve missing inputs and prepare a current kit.")
    if not db.execute(
        "select 1 from drafts where job=? and kit=?", (packet.job, json.dumps(kit))
    ).fetchone():
        raise ValueError("Prepare and review the local kit first.")


def approve(db, packet, *, confirmed=False):
    if confirmed is not True:
        raise ValueError("Confirm all fields and required attachments.")
    with db:
        db.execute("begin immediate")
        validate(db, packet)
        last = latest(db, packet.job)
        if last and last["phase"] in ("started", "uncertain", "submitted"):
            raise ValueError("Check the previous outcome before continuing.")
        stamp = core.now().isoformat()
        if last and last["phase"] == "approved":
            if last["digest"] == packet.digest:
                return last["id"]
            db.execute(
                "update handoffs set phase='invalidated',updated=? where id=?",
                (stamp, last["id"]),
            )
        return db.execute(
            "insert into handoffs(job,digest,phase,created,updated) values(?,?,'approved',?,?)",
            (packet.job, packet.digest, stamp, stamp),
        ).lastrowid


def begin(db, packet, attempt):
    """Atomically consume one approval. A replay never issues a second link."""
    with db:
        db.execute("begin immediate")
        row = latest(db, packet.job)
        if not row or row["id"] != attempt or row["phase"] != "approved":
            raise ValueError("No unused approval for this attempt.")
        try:
            validate(db, packet)
            if row["digest"] != packet.digest:
                raise ValueError("Changed payload")
        except ValueError:
            db.execute(
                "update handoffs set phase='invalidated',updated=? where id=?",
                (core.now().isoformat(), attempt),
            )
        else:
            db.execute(
                "update handoffs set phase='started',updated=? where id=?",
                (core.now().isoformat(), attempt),
            )
            core.record_event(
                db,
                packet.job,
                "needs-input",
                f"Manual handoff #{attempt} awaiting outcome",
            )
            return packet.kit["link"]
    raise ValueError(
        "Approval invalidated. Review the current kit, answers and attachments."
    )


def reconcile(db, job, attempt, outcome, *, receipt="", attest=False, checked=False):
    with db:
        db.execute("begin immediate")
        row = latest(db, job)
        if (
            not row
            or row["id"] != attempt
            or row["phase"] not in ("started", "uncertain")
        ):
            raise ValueError(
                "This attempt has already been resolved or is unavailable."
            )
        if (
            row["phase"] == "started"
            and db.execute(
                "select 1 from email_applications where attempt=?", (attempt,)
            ).fetchone()
            and core.now() - datetime.fromisoformat(row["created"])
            < timedelta(minutes=2)
        ):
            raise ValueError(
                "Gmail may still be processing. Check Sent and wait two minutes before reconciling."
            )
        if (
            checked
            and outcome != "not sent"
            or (receipt.strip() or attest)
            and outcome != "submitted"
        ):
            raise ValueError("Choose a consistent outcome and confirmation.")
        if outcome == "submitted":
            proof = core.submission_proof(receipt, attest)
            state = "submitted"
        elif outcome == "not sent" and checked is True:
            proof = "Owner checked portal and confirmed no submission"
            state = "drafted"
        elif outcome == "uncertain":
            if row["phase"] == "uncertain":
                return
            proof = "Outcome unclear. Check the portal or receipt before continuing."
            state = "needs-input"
        else:
            raise ValueError(
                "Check the portal and explicitly confirm no submission before retrying."
            )
        db.execute(
            "update handoffs set phase=?,proof=?,updated=? where id=?",
            (outcome, proof, core.now().isoformat(), attempt),
        )
        core.record_event(db, job, state, proof)
