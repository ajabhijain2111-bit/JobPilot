import base64
from email import policy
from email.parser import BytesParser
from unittest.mock import Mock

import pytest

from jobpilot import core, gmail, mail


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(gmail, "get", Mock(side_effect=AssertionError))
    monkeypatch.setattr(gmail, "load", Mock(return_value=Mock(token="fake")))
    monkeypatch.setattr(gmail.requests, "post", Mock(side_effect=AssertionError))
    d = core.connect(path=tmp_path / "mail.db")
    core.demo(d)
    yield d
    d.close()


def test_mismatch(db, monkeypatch):
    monkeypatch.setattr(gmail, "identity", lambda creds, mode: mode + "@example.org")
    gmail.check_owner(db, None, "read", True)
    with pytest.raises(ValueError):
        gmail.sender(db)


def test_owner_only_and_incident(db, monkeypatch):
    monkeypatch.setattr(gmail, "identity", lambda *args: "owner@example.org")
    gmail.check_owner(db, None, "read", True)
    post = Mock(return_value=Mock(status_code=200, json=lambda: {"id": "sent"}))
    monkeypatch.setattr(gmail.requests, "post", post)
    with db:
        db.execute("insert into notifications(message) values('Account issue')")
    for _ in range(2):
        mail.deliver(db, gmail.sender(db))
    post.assert_called_once()
    raw = base64.urlsafe_b64decode(post.call_args.kwargs["json"]["raw"])
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    assert msg["To"] == "owner@example.org" and not msg["Cc"] and not msg["Bcc"]
    assert "Account issue" in msg.get_content()


def test_paginated_replay(db, monkeypatch):
    queries = set(gmail.queries(db))
    assert any("Sample 1" in q for q in queries)
    raw = base64.urlsafe_b64encode(
        b"Subject: Interview invitation\r\n\r\nSample 1 Vision ML intern"
    ).decode()

    def fake(creds, url, **kw):
        if url.endswith("/messages"):
            assert kw["q"] in queries and "-from:me" in kw["q"]
            if not kw.get("pageToken"):
                return {"nextPageToken": "next"}
            return {"messages": [{"id": "a"}]}
        return {"raw": raw, "threadId": "abc"}

    monkeypatch.setattr(gmail, "get", fake)
    assert gmail.sync(db, None) == 1
    assert gmail.sync(db, None) == 0
    assert len(mail.pending(db)) == 1


def test_ambiguous_deadlines():
    assert not mail.deadline("due 2027-01-01 15:00")
    assert not mail.deadline("due 2027-01-01T15:00Z or due 2027-01-01T16:00Z")
