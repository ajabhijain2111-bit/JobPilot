import json
from io import BytesIO
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

from jobpilot import aws_worker, cloud, core, india


class Conflict(Exception):
    def __init__(self):
        self.response = {"ResponseMetadata": {"HTTPStatusCode": 412}}


class Storage:
    def __init__(self, db):
        control = dict(
            cloud.settings(db), enabled=False, jooble=True, generation="first"
        )
        self.files = {
            "control.json": json.dumps(control).encode(),
            "jooble.key": b"example-key",
        }
        self.calls = []

    def put_object(self, *, Key, Body, Bucket, IfNoneMatch=None, IfMatch=None):
        if IfNoneMatch == "*" and Key in self.files:
            raise Conflict()
        if IfMatch:
            assert IfMatch == str(hash(self.files[Key]))
        self.files[Key] = Body

    def get_object(self, *, Key, Bucket):
        self.calls.append(Key)
        data = self.files[Key]
        return {"Body": BytesIO(data), "ETag": str(hash(data))}

    def get_paginator(self, kind):
        return self

    def paginate(self, Bucket, Prefix):
        return [{"Contents": [{"Key": k} for k in self.files if k.startswith(Prefix)]}]


@pytest.fixture
def setup(tmp_path, monkeypatch):
    db = core.connect(path=tmp_path / "local.db")
    core.save(
        db, core.Profile(year=2028, modes="remote", paid_only=True, part_time_only=True)
    )
    store = Storage(db)
    monkeypatch.setattr(cloud, "client", lambda: (store, "test"))
    monkeypatch.setattr(cloud, "MARKER", tmp_path / "aws.enabled")
    monkeypatch.delenv("JOOBLE_IN_API_KEY", raising=False)
    monkeypatch.setattr(india, "jooble", Mock(return_value=[]))
    monkeypatch.setattr(
        india,
        "board_jobs",
        Mock(
            return_value=[
                core.Job(
                    company="Example",
                    title="Remote Python Intern",
                    mode="remote",
                    source="lever",
                    posting="123",
                    url="https://example.org/jobs/123",
                ),
                core.Job(
                    company="Example",
                    title="Unpaid remote intern",
                    paid="no",
                    mode="remote",
                ),
            ]
        ),
    )
    yield store, db
    db.close()


def test_worker_and_sync(setup):
    store, db = setup
    assert set(cloud.settings(db)["profile"]) == {
        "modes",
        "paid_only",
        "part_time_only",
    }
    assert aws_worker.execute(store, "test") == "stopped"
    assert "jooble.key" not in store.calls
    cloud.remote("resume")
    assert aws_worker.execute(store, "test") == "complete"
    assert india.jooble.call_count == len(india.QUERIES)
    assert aws_worker.execute(store, "test") == "already started"
    assert cloud.remote("status")["last"]["state"] == "complete"
    assert cloud.sync(db) == 1
    core.status(db, 1, "submitted", "proof")
    snapshot = cloud.remote("sync")["jobs"]
    store.calls.clear()
    assert cloud.sync(db) == 0
    assert store.calls == ["control.json"]
    assert cloud.merge(db, snapshot) == 0
    assert len(core.jobs(db)) == 1 and core.submitted(db, 1)
    assert cloud.remote("stop")["enabled"] is False
    assert aws_worker.execute(store, "test") == "stopped"


def test_stop_in_flight_and_resume(setup):
    store, _ = setup
    cloud.remote("resume")

    def interrupt(*args):
        cloud.remote("stop")
        cloud.remote("resume")
        return []

    india.board_jobs.side_effect = interrupt
    assert aws_worker.execute(store, "test") == "stopped"
    india.board_jobs.assert_called_once()
    india.jooble.assert_not_called()
    assert not any(k.startswith("results/") for k in store.files)


def test_aws_controls(setup, monkeypatch, tmp_path):
    store, _ = setup
    cloud.MARKER.touch()
    connect = core.connect
    monkeypatch.setattr(
        core, "connect", lambda sample: connect(path=tmp_path / "local.db")
    )
    app = AppTest.from_file(str(core.ROOT / "app.py"), default_timeout=20).run()
    assert app.button[0].label == "Resume daily search"
    app.button[0].click().run()
    assert app.button[0].label == "Stop daily search"
    app.button[0].click().run()
    assert not app.exception and not cloud.remote("status")["enabled"]
    store.files.clear()
    app.run()
    assert app.error and not app.exception
    assert not any("AWS search stopped" in w.value for w in app.warning)
