import json
from datetime import UTC, datetime
from unittest.mock import MagicMock, Mock

import pytest
from streamlit.testing.v1 import AppTest

from jobpilot import core as c
from jobpilot import daily, daily_ui, india
from jobpilot import discovery as d


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(india, "jooble_key", lambda: "")
    monkeypatch.setattr(d, "read", Mock(side_effect=AssertionError("Live read")))
    monkeypatch.setattr(c, "now", lambda: datetime(2026, 12, 14, 3, 30, tzinfo=UTC))


@pytest.fixture
def db(tmp_path):
    conn = c.connect(path=tmp_path / "owner.sqlite")
    yield conn
    conn.close()


def test_india_feeds(monkeypatch):
    lever = {
        "id": "123",
        "text": "Software Engineer Intern",
        "hostedUrl": "https://jobs.lever.co/x/123",
        "categories": {"location": "Bengaluru"},
    }
    ashby = {
        "id": "abcd",
        "title": "ML Intern",
        "jobUrl": "https://jobs.ashbyhq.com/x/abcd",
        "isListed": True,
        "location": "Remote - India",
        "workplaceType": "Remote",
    }
    read = Mock(
        side_effect=[
            {
                "jobs": [
                    lever,
                    dict(lever, country="US"),
                    dict(lever, text="Engineer"),
                    dict(lever, categories={"location": "Remote"}),
                ]
            },
            {
                "jobs": [
                    ashby,
                    dict(ashby, isListed=False),
                    dict(ashby, location="Indiana"),
                    dict(ashby, location="Remote"),
                    dict(ashby, jobUrl="http://example.org"),
                ]
            },
        ]
    )
    monkeypatch.setattr(d, "read", read)
    [a] = india.board_jobs("lever", "x", "X")
    [b] = india.board_jobs("ashby", "x", "X")
    assert a.posting == "123" and b.mode == "remote" and b.remote_allowed == ""
    assert read.call_count == 2
    with pytest.raises(ValueError):
        india.board_jobs("lever", "../secret", "X")


def test_replay_pause_time_and_restart(db, monkeypatch, tmp_path):
    job = c.Job(
        title="AI intern",
        company="Example",
        source="lever/x",
        posting="z",
        url="https://example.org/z",
    )
    worker = Mock(return_value=[job])
    monkeypatch.setattr(india, "board_jobs", worker)
    assert daily.check(db) == "paused"
    daily.enable(db, True)
    with monkeypatch.context() as m:
        m.setattr(c, "now", lambda: datetime(2026, 12, 14, 3, 29, tzinfo=UTC))
        assert daily.check(db).startswith("scheduled")
    worker.assert_not_called()
    assert daily.check(db) == "complete"
    c.status(db, 1, "submitted", "proof")
    daily.enable(db, False)
    db.close()
    other = c.connect(path=tmp_path / "owner.sqlite")
    assert daily.check(other, True) == "paused"
    daily.enable(other, True)
    assert daily.check(other) == "already checked today"
    assert daily.check(other, True) == "complete"
    assert len(c.jobs(other)) == 1 and c.submitted(other, 1)
    assert other.execute("select sum(added) from search_results").fetchone()[0] == 1
    assert other.execute("select count(*) from events").fetchone()[0] == 1
    other.close()


def test_cancel_in_flight(db, monkeypatch):
    daily.enable(db, True)

    def pause(*args):
        assert daily.start(db, True) == "already running"
        daily.enable(db, False)
        daily.enable(db, True)
        return [c.Job(title="AI intern", company="Sample")]

    monkeypatch.setattr(india, "board_jobs", pause)
    assert daily.check(db) == "stopped"
    assert not c.jobs(db)


def test_source_failure(db, monkeypatch):
    daily.enable(db, True)

    def fetch(provider, *args):
        if provider == "lever":
            raise ValueError("sensitive")
        return []

    monkeypatch.setattr(india, "board_jobs", fetch)
    assert daily.check(db) == "partial"
    assert "sensitive" not in "".join(db.iterdump())


def test_jooble(db, monkeypatch):
    secret = "synthetic-jooble"
    monkeypatch.setattr(india, "jooble_key", lambda: secret)
    client = MagicMock()
    client.__enter__.return_value = client
    response = MagicMock(status_code=200)
    response.__enter__.return_value = response
    response.iter_content.return_value = [
        json.dumps(
            {
                "jobs": [
                    {
                        "id": 4,
                        "title": "Python Intern",
                        "location": "India",
                        "company": "E",
                        "snippet": "example",
                        "link": "https://example.org/listing",
                    }
                ]
            }
        ).encode()
    ]
    client.post.return_value = response
    monkeypatch.setattr(india.requests, "Session", lambda: client)
    [job] = india.jooble(db, "python intern")
    assert (
        not job.url
        and job.listing_url
        and not client.post.call_args.kwargs["allow_redirects"]
    )
    c.add(db, job)
    response.status_code = 429
    with pytest.raises(ValueError) as e:
        india.jooble(db, "python intern")
    assert secret not in str(e.value) and secret not in "".join(db.iterdump())
    with db:
        db.execute("update jooble_calls set used=90")
    with pytest.raises(ValueError):
        india.jooble(db, "python intern")
    assert client.post.call_count == 2


def test_cross_platform(db):
    j = c.Job(
        title="AI Intern",
        company="Example",
        source="greenhouse/x",
        posting="1",
        url="https://example.org/1",
        requisition="ABC",
    )
    c.add(db, j)
    c.status(db, 1, "submitted", attest=True)
    other = j.model_copy(
        update={"source": "lever/x", "url": "https://example.org/2", "posting": "2"}
    )
    assert c.add(db, other) == 1
    k = c.add(db, other.model_copy(update={"posting": "3", "requisition": ""}))
    with pytest.raises(ValueError):
        c.status(db, k, "submitted", attest=True)
    different = c.add(
        db, other.model_copy(update={"posting": "4", "requisition": "DEF"})
    )
    c.status(db, different, "submitted", attest=True)


def test_controls(tmp_path, monkeypatch):
    connect = c.connect
    path = tmp_path / "dashboard.db"
    monkeypatch.setattr(c, "connect", lambda sample: connect(path=path))
    launch = Mock()
    monkeypatch.setattr(daily_ui, "launch", launch)
    app = AppTest.from_file(str(c.ROOT / "app.py"), default_timeout=20).run()
    assert app.radio[0].value == "Private"
    app.button[0].click().run()
    assert not app.exception and app.button[0].label == "Stop daily search"
    launch.assert_called_once_with(False)
    app.button[0].click().run()
    assert app.button[0].label == "Resume daily search"
    assert app.button[1].disabled
    conn = connect(path=path)
    assert not daily.control(conn)["enabled"]
    conn.close()
