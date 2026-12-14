from datetime import UTC, datetime
from email.message import EmailMessage
from unittest.mock import Mock

import pytest

from jobpilot import core, mail


@pytest.fixture
def db(tmp_path):
    d = core.connect(path=tmp_path / "inbox.sqlite")
    core.demo(d)
    second = core.jobs(d)[2].model_copy(update={"company": "Sample 1"})
    with d:
        d.execute("update jobs set data=? where id=2", (second.model_dump_json(),))
    core.status(d, 1, "submitted", attest=True)
    core.status(d, 2, "saved")
    yield d
    d.close()


def mime(subject, plain="", html=""):
    m = EmailMessage()
    m["Subject"] = subject
    m["From"] = "team@example.org"
    m.set_content(plain)
    if html:
        m.add_alternative(html, subtype="html", cte="base64")
    m.add_attachment(
        b"Interview invitation",
        maintype="application",
        subtype="octet-stream",
        filename="ignored",
    )
    return m.as_bytes()


def test_hidden(db):
    raw = mime(
        "Recommended jobs",
        "",
        """<p>Vision ML intern Sample 1</p>
    <!-- shortlisted --><span style="display: none">shortlisted</span>
    <b hidden>assessment</b><blockquote>interview</blockquote>
    <div class="gmail_quote">invitation</div>""",
    )
    assert "shortlisted" not in mail.visible(raw)
    assert mail.ingest(db, "a", "t", raw) == "recommendation"
    assert not mail.pending(db)


def test_saved_and_receipt(db):
    assert (
        mail.ingest(db, "b", "t", mime("You saved Speech ML intern", "Sample 2"))
        == "saved"
    )
    assert (
        mail.ingest(
            db, "c", "u", mime("Application received", "Speech ML intern Sample 2")
        )
        == "receipt"
    )
    assert not mail.pending(db)
    assert (
        db.execute("select status from applications where job=2").fetchone()[0]
        == "saved"
    )


def test_assessment_once(db):
    raw = mime(
        "Assessment for Vision ML intern", "Sample 1. Complete by 2027-01-02T13:00:00Z"
    )
    for _ in range(2):
        mail.ingest(db, "d", "thread", raw)
    assert len(mail.pending(db)) == 1
    text = mail.pending(db)[0]["body"]
    assert "18:30 IST" in text and "Sample 1" in text and "mail.google.com" in text
    assert (
        db.execute("select status from applications where job=1").fetchone()[0]
        == "employer replied"
    )
    assert (
        db.execute("select status from applications where job=2").fetchone()[0]
        == "saved"
    )
    send = Mock()
    mail.deliver(db, send)
    mail.deliver(db, send)
    send.assert_called_once()


def test_uncertain(db):
    mail.ingest(db, "z", "t", mime("Interview invitation", "Sample 1 Vision ML intern"))
    send = Mock(side_effect=TimeoutError())
    mail.deliver(db, send)
    mail.deliver(db, send)
    send.assert_called_once()
    assert db.execute("select state from outbox").fetchone()[0] == "uncertain"


def test_ambiguous_and_thread(db):
    mail.ingest(db, "x", "test", mime("Sample 1 interview invitation"))
    assert not mail.pending(db)
    assert db.execute("select kind from inbox").fetchone()[0] == "review"
    mail.resolve(db, "x", 1, trust=True)
    mail.ingest(db, "y", "test", mime("Please provide your availability"))
    assert len(mail.pending(db)) == 2


def test_digest(db):
    mail.ingest(db, "x", "t", mime("Interview invitation", "Vision ML intern Sample 1"))
    send = Mock()
    mail.deliver(db, send, True, datetime(2027, 1, 1, 14, 29, tzinfo=UTC))
    send.assert_not_called()
    mail.deliver(db, send, True, datetime(2027, 1, 1, 14, 30, tzinfo=UTC))
    send.assert_called_once()
