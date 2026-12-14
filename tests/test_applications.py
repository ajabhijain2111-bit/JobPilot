import base64
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from email import policy
from email.parser import BytesParser
from unittest.mock import MagicMock, Mock

import pytest
from streamlit.testing.v1 import AppTest

from jobpilot import applications as a
from jobpilot import core, gmail, handoff, india, resumes


@pytest.mark.parametrize("kind,port", [("web", 8765), ("installed", 0)])
def test_application_redirect(tmp_path, monkeypatch, kind, port):
    monkeypatch.setattr(gmail, "PRIVATE", tmp_path)
    client = {
        "client_id": "example",
        "client_secret": "test",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
    path = tmp_path / "client-applications.json"
    path.write_text(json.dumps({kind: client}), encoding="utf-8-sig")
    flow = gmail.InstalledAppFlow.from_client_config(
        {kind: client}, gmail.SCOPES["applications"]
    )
    run = Mock(side_effect=TimeoutError)
    monkeypatch.setattr(flow, "run_local_server", run)
    monkeypatch.setattr(
        gmail.InstalledAppFlow, "from_client_config", Mock(return_value=flow)
    )
    with pytest.raises(TimeoutError):
        gmail.authorize(None, "applications")
    args = run.call_args.kwargs
    assert args["host"] == "127.0.0.1" and args["port"] == port
    assert args["redirect_uri_trailing_slash"]
    if port:
        assert gmail.WEB_REDIRECT == f"http://{args['host']}:{port}/"
    client["token_uri"] = "https://example.org/token"
    path.write_text(json.dumps({kind: client}))
    with pytest.raises(ValueError):
        gmail.authorize(None, "applications")
    run.assert_called_once()


def test_incomplete_consent_never_saves(monkeypatch):
    flow = Mock()
    monkeypatch.setattr(gmail, "oauth_client", lambda _: ({}, 0))
    monkeypatch.setattr(
        gmail.InstalledAppFlow, "from_client_config", Mock(return_value=flow)
    )
    save = Mock()
    monkeypatch.setattr(gmail, "write_token", save)
    warning = Warning("private provider data")
    warning.new_scope = ["openid"]
    flow.run_local_server.side_effect = warning
    with pytest.raises(gmail.ConsentError, match="Send email") as error:
        gmail.authorize(None, "applications")
    assert "private provider data" not in str(error.value)
    flow.run_local_server.side_effect = None
    credentials = flow.run_local_server.return_value
    credentials.granted_scopes = []
    credentials.scopes = gmail.SCOPES["applications"]
    with pytest.raises(gmail.ConsentError, match="Send email"):
        gmail.authorize(None, "applications")
    credentials.granted_scopes = credentials.scopes
    monkeypatch.setattr(gmail, "identity", lambda *_: "other@example.org")
    monkeypatch.setattr(resumes, "load", lambda: Mock(email="owner@example.org"))
    with pytest.raises(gmail.ConsentError, match="resume"):
        gmail.authorize(None, "applications")
    save.assert_not_called()


@pytest.fixture
def setup(tmp_path, monkeypatch):
    template = core.ROOT / "fixtures/resume.example.json"
    profile = resumes.load(template)
    monkeypatch.setattr(resumes, "load", lambda: profile)
    monkeypatch.setattr(resumes, "PROFILE", template)
    monkeypatch.setattr(gmail, "PRIVATE", tmp_path)
    monkeypatch.setattr(gmail, "load", Mock(return_value=Mock(token="test")))
    monkeypatch.setattr(gmail, "identity", lambda *_: profile.email)
    client = MagicMock()
    client.__enter__.return_value = client
    client.post.return_value = Mock(status_code=200, json=lambda: {"id": "abc123"})
    monkeypatch.setattr(a.requests, "Session", lambda: client)
    db = core.connect(path=tmp_path / "private.db")
    core.save(
        db, core.Profile(year=2028, modes="remote", part_time_only=True, paid_only=True)
    )
    job = core.Job(
        title="Backend intern",
        company="Example",
        mode="remote",
        location="India",
        role="internship",
        paid="yes",
        part_time="yes",
        authorization="yes",
        hours="yes",
        duration="yes",
        must="yes",
        availability="yes",
        open="yes",
        remote_allowed="yes",
        deadline="2030-01-01T09:00+05:30",
        years="2028",
        required="SQL",
        url="https://example.org/jobs/1",
    )
    core.add(db, job)
    gmail.check_owner(db, None, "applications", True)
    email = a.preview(
        db,
        1,
        ["api"],
        "jobs@example.org",
        "Apply by email to jobs@example.org",
        "Backend intern",
        "Please find my resume attached.",
    )
    yield db, email, client
    db.close()


def test_suggested_route(setup):
    db, _, _ = setup
    job = core.jobs(db)[1].model_copy(
        update={
            "source": "lever/abc",
            "description": "Apply by email to jobs@example.org.",
        }
    )
    assert a.suggested_route(job)[0] == "jobs@example.org"
    assert not a.suggested_route(job.model_copy(update={"source": "jooble/in"}))[0]
    for text in [
        "Report fraud at careers@example.org",
        "Do not send your CV to hr@example.org",
        "Send a CV to support@example.org",
        "Send your CV to one@example.org or two@example.org",
    ]:
        assert not a.suggested_route(job.model_copy(update={"description": text}))[0]


def test_exact_message(setup):
    db, email, client = setup
    assert a.send_once(db, email, email.digest) == "abc123"
    client.post.assert_called_once()
    assert client.post.call_args.args[0] == gmail.BASE + "messages/send"
    assert not client.post.call_args.kwargs["allow_redirects"]
    raw = base64.urlsafe_b64decode(client.post.call_args.kwargs["json"]["raw"])
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    assert (
        msg["To"] == email.recipient
        and msg["From"] == email.sender
        and not msg["Cc"]
        and not msg["Bcc"]
    )
    assert (
        msg["Subject"] == email.subject
        and msg.get_body().get_content().strip() == email.body
    )
    [pdf] = msg.iter_attachments()
    assert (
        pdf.get_payload(decode=True) == email.attachment
        and pdf.get_filename() == "Resume.pdf"
    )
    assert core.submitted(db, 1) and "abc123" in handoff.latest(db, 1)["proof"]
    with pytest.raises(ValueError):
        a.send_once(db, email, email.digest)
    client.post.assert_called_once()


def test_no_replay_after_failure(setup):
    db, email, client = setup
    client.post.side_effect = TimeoutError("private")
    assert a.send_once(db, email, email.digest) is None
    row = handoff.latest(db, 1)
    assert row["phase"] == "uncertain"
    assert not core.submitted(db, 1)
    with pytest.raises(ValueError):
        a.send_once(db, email, email.digest)
    with pytest.raises(ValueError):
        core.status(db, 1, "saved")
    handoff.reconcile(db, 1, row["id"], "not sent", checked=True)
    with pytest.raises(ValueError):
        a.send_once(db, email, email.digest)
    client.post.assert_called_once()


@pytest.mark.parametrize(
    "change",
    [
        {"body": "new text"},
        {"subject": "new title"},
        {"recipient": "other@example.org"},
        {"attachment": b"modified"},
        {"instructions": "other"},
    ],
)
def test_approval_changed(setup, change):
    db, email, client = setup
    with pytest.raises(ValueError):
        a.send_once(db, replace(email, **change), email.digest)
    client.post.assert_not_called()


@pytest.mark.parametrize(
    "recipient",
    [
        "fraud@example.org",
        "no-reply@example.org",
        "x@example.org, y@example.org",
        "x@example.org\nBcc: y@example.org",
    ],
)
def test_unsafe_address(setup, recipient):
    db, email, client = setup
    altered = replace(email, recipient=recipient, instructions="Apply to " + recipient)
    with pytest.raises(ValueError):
        a.send_once(db, altered, altered.digest)
    client.post.assert_not_called()


@pytest.mark.parametrize(
    "field,value",
    [
        ("paid", ""),
        ("part_time", "no"),
        ("remote_allowed", ""),
        ("mode", "onsite"),
        ("hours", ""),
        ("availability", ""),
        ("url", ""),
        ("deadline", None),
    ],
)
def test_unknown_or_ineligible(setup, field, value):
    db, email, client = setup
    job = core.jobs(db)[1].model_copy(update={field: value})
    with db:
        db.execute("update jobs set data=? where id=1", (job.model_dump_json(),))
    with pytest.raises(ValueError):
        a.send_once(db, email, email.digest)
    client.post.assert_not_called()


def test_mismatch_and_changed_resume(setup, monkeypatch):
    db, email, client = setup
    with monkeypatch.context() as m:
        m.setattr(gmail, "identity", lambda *_: "someone@example.org")
        with pytest.raises(ValueError):
            a.send_once(db, email, email.digest)
    resumes.load().activities = "Edited"
    with pytest.raises(ValueError):
        a.send_once(db, email, email.digest)
    client.post.assert_not_called()


def test_race(setup, tmp_path):
    _, email, client = setup

    def approve(_):
        conn = core.connect(path=tmp_path / "private.db")
        try:
            return a.send_once(conn, email, email.digest)
        except ValueError:
            return None
        finally:
            conn.close()

    with ThreadPoolExecutor(3) as pool:
        assert list(pool.map(approve, range(3))).count("abc123") == 1
    client.post.assert_called_once()


def test_filters(setup):
    db, _, _ = setup
    profile = core.profile(db)
    job = core.jobs(db)[1].model_copy(
        update={
            "mode": "",
            "description": "remote part time",
            "paid": "",
            "part_time": "",
        }
    )
    assert india.fits_search(job, profile)
    assert not india.fits_search(
        job.model_copy(update={"description": "remote full-time"}), profile
    )
    assert not india.fits_search(
        job.model_copy(update={"description": "unpaid remote internship"}), profile
    )
    assert not india.fits_search(
        job.model_copy(update={"description": "hybrid remote"}), profile
    )
    assert {"paid", "part_time"}.issubset(
        core.evaluate(job, profile, [], core.now())["unknown"]
    )


def test_ui_approval(setup, monkeypatch, tmp_path):
    db, _, client = setup
    gmail.token_path("applications").touch()
    connect = core.connect
    monkeypatch.setattr(
        core, "connect", lambda sample: connect(path=tmp_path / "private.db")
    )
    app = AppTest.from_file(str(core.ROOT / "app.py"), default_timeout=20).run()
    app.radio[1].set_value("Resumes").run()
    assert not any(b.label == "Connect Gmail for applications" for b in app.button)
    verify = next(b for b in app.button if b.label == "Check Gmail connection")
    verify.click().run()
    assert any("Gmail connected" in s.value for s in app.success)
    with monkeypatch.context() as patch:
        patch.setattr(gmail, "load", Mock(side_effect=ValueError("sensitive")))
        next(b for b in app.button if b.label == "Check Gmail connection").click().run()
        assert any("Could not verify Gmail" in w.value for w in app.warning)
        assert not app.exception and all(
            "sensitive" not in w.value for w in app.warning
        )
    client.post.assert_not_called()
    app.text_input[0].set_value("jobs@example.org")
    app.text_area[0].set_value("Apply by email at jobs@example.org").run()
    assert not app.exception
    client.post.assert_not_called()
    app.checkbox[0].check().run()
    next(b for b in app.button if b.label.startswith("Approve and send")).click().run()
    assert not app.exception and app.success and core.submitted(db, 1)
    app.run()
    client.post.assert_called_once()
