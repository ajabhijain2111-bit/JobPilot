import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from streamlit.testing.v1 import AppTest

from jobpilot import core as c
from jobpilot import handoff as h


@pytest.fixture
def db(tmp_path):
    d = c.connect(path=tmp_path / "owner.sqlite")
    c.demo(d)
    yield d
    d.close()


@pytest.fixture
def packet(db):
    return h.Packet(
        job=1,
        kit=c.draft(db, 1),
        answers=[("Availability", "Weekends only")],
        files=[h.attachment("sample.pdf", b"synthetic file")],
    )


def test_consent_and_inputs(db, packet):
    with pytest.raises(ValueError):
        h.approve(db, packet)
    for answer in ["", "?", "Unknown", "TBD"]:
        unknown = packet.model_copy(update={"answers": (("Available?", answer),)})
        with pytest.raises(ValueError):
            h.approve(db, unknown, confirmed=True)
    with pytest.raises(ValueError):
        h.attachment("../file.pdf", b"bytes")
    with pytest.raises(ValueError):
        h.attachment("file.exe", b"bytes")
    with pytest.raises(ValueError):
        h.attachment("empty.pdf", b"")
    assert not h.latest(db, 1)
    n = h.approve(db, packet, confirmed=True)
    assert h.approve(db, packet, confirmed=True) == n
    assert packet.digest == h.latest(db, 1)["digest"]
    dump = "\n".join(db.iterdump())
    assert "Weekends only" not in dump and "synthetic file" not in dump


@pytest.mark.parametrize(
    "change",
    [
        "attachment",
        "answer",
        "employer",
        "role",
        "link",
        "draft",
        "evidence",
        "deadline",
    ],
)
def test_changed_packet(db, packet, change, monkeypatch):
    attempt = h.approve(db, packet, confirmed=True)
    changed = packet.model_copy(deep=True)
    if change == "attachment":
        changed = packet.model_copy(
            update={"files": (h.attachment("sample.pdf", b"synthetic edit"),)}
        )
    elif change == "answer":
        changed = packet.model_copy(update={"answers": (("Availability", "Monday"),)})
    elif change == "employer":
        changed.kit["job"]["company"] = "Other"
    elif change == "role":
        changed.kit["job"]["title"] = "Other"
    elif change == "link":
        changed.kit["link"] = "https://example.org/other"
    elif change == "draft":
        changed.kit["text"] = "Different"
    elif change == "evidence":
        with db:
            db.execute("delete from evidence where id=1")
    else:
        end = c.jobs(db)[1].deadline
        monkeypatch.setattr(c, "now", lambda: end)
    with pytest.raises(ValueError):
        h.begin(db, changed, attempt)
    assert h.latest(db, 1)["phase"] == "invalidated"
    with pytest.raises(ValueError):
        h.begin(db, packet, attempt)


def test_restart_and_reconcile(db, packet, tmp_path):
    n = h.approve(db, packet, confirmed=True)
    assert h.begin(db, packet, n) == packet.kit["link"]
    db.close()
    d = c.connect(path=tmp_path / "owner.sqlite")
    assert h.latest(d, 1)["phase"] == "started"
    assert 1 not in [r["id"] for r in c.top(d)]
    h.reconcile(d, 1, n, "uncertain")
    with pytest.raises(ValueError):
        h.approve(d, packet, confirmed=True)
    with pytest.raises(ValueError):
        h.begin(d, packet, n)
    with pytest.raises(ValueError):
        c.status(d, 1, "saved")
    with pytest.raises(ValueError):
        h.reconcile(d, 1, n, "not sent")
    with pytest.raises(ValueError):
        h.reconcile(d, 1, n, "submitted")
    with pytest.raises(ValueError):
        h.reconcile(d, 1, n, "submitted", attest=True, checked=True)
    h.reconcile(d, 1, n, "not sent", checked=True)
    again = h.approve(d, packet, confirmed=True)
    assert again != n
    with pytest.raises(ValueError):
        h.begin(d, packet, n)
    h.begin(d, packet, again)
    h.reconcile(d, 1, again, "submitted", receipt="PORTAL-42")
    assert h.latest(d, 1)["proof"] == "receipt: PORTAL-42"
    with pytest.raises(ValueError):
        h.reconcile(d, 1, again, "submitted", attest=True)
    with pytest.raises(ValueError):
        c.status(d, 1, "submitted", attest=True)
    c.status(d, 1, "employer replied")
    with pytest.raises(ValueError):
        c.status(d, 1, "shortlist")
    assert (
        d.execute("select count(*) from events where status='submitted'").fetchone()[0]
        == 1
    )
    d.close()


def test_concurrent_start(db, packet, tmp_path):
    n = h.approve(db, packet, confirmed=True)

    def start(_):
        d = c.connect(path=tmp_path / "owner.sqlite")
        try:
            return h.begin(d, packet, n)
        except ValueError:
            return None
        finally:
            d.close()

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(start, range(4)))
    assert results.count(packet.kit["link"]) == 1
    h.reconcile(db, 1, n, "submitted", attest=True)
    assert h.latest(db, 1)["proof"] == "owner attestation"


def test_ui_handoff(monkeypatch, tmp_path):
    connect = c.connect
    monkeypatch.setattr(c, "connect", lambda demo: connect(path=tmp_path / "demo.db"))
    app = AppTest.from_file(str(c.ROOT / "app.py"), default_timeout=20).run()
    app.radio[0].set_value("Demo").run()
    app.radio[1].set_value("Application").run()

    def click(label):
        next(b for b in app.button if b.label == label).click().run()
        assert not app.exception and not app.error

    app.checkbox[0].check().run()
    click("Approve this exact application")
    app.number_input[0].set_value(1).run()
    assert app.warning and not any(
        b.label == "Start manual handoff" for b in app.button
    )
    app.text_input[0].set_value("Availability")
    app.text_area[0].set_value("Weekends").run()
    app.checkbox[0].check().run()
    click("Approve this exact application")
    click("Start manual handoff")
    assert app.selectbox[1].value == "uncertain"
    click("Record handoff outcome")
    assert app.warning
    app.selectbox[1].select("submitted")
    app.checkbox[0].check()
    click("Record handoff outcome")
    d = connect(path=tmp_path / "demo.db")
    assert h.latest(d, 1)["phase"] == "submitted"
    d.close()


def test_upgrade_and_listing_edits(tmp_path):
    path = tmp_path / "v2.db"
    d = sqlite3.connect(path)
    for name in ("schema.sql", "mail.sql"):
        d.executescript((c.ROOT / "jobpilot" / name).read_text())
    d.execute("insert into notifications(message) values('existing')")
    d.commit()
    d.close()
    d = c.connect(path=path)
    assert d.execute("pragma user_version").fetchone()[0] == 4
    assert d.execute("select message from notifications").fetchone()[0] == "existing"
    kit = c.demo(d)[0]
    packet = h.Packet(job=1, kit=kit, answers=[], files=[])
    n = h.approve(d, packet, confirmed=True)
    j = c.jobs(d)[1]
    with d:
        for item in [j.model_copy(update={"title": "Changed"}), j]:
            d.execute("update jobs set data=? where id=1", (item.model_dump_json(),))
    assert h.latest(d, 1)["phase"] == "invalidated"
    with pytest.raises(ValueError):
        h.begin(d, packet, n)
    d.close()
