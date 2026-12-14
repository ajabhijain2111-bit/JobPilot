from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import Mock

import pytest
from docx import Document
from pypdf import PdfWriter

from jobpilot import core as c
from jobpilot import polish as ai


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    spy = Mock(side_effect=AssertionError("Unexpected connection"))
    monkeypatch.setattr(ai, "send", spy)
    monkeypatch.setattr(ai, "setting", lambda k, default="": default)
    yield
    spy.assert_not_called()


@pytest.fixture
def db(tmp_path):
    db = c.connect(path=tmp_path / "test.db")
    c.demo(db)
    yield db
    db.close()


def test_demo(db, tmp_path):
    assert len(c.jobs(db)) == 10
    assert [m["score"] for m in c.top(db)] == [100, 93, 85]
    assert c.rank(db) == c.rank(db)
    assert len(c.demo(db)) == 3
    assert db.execute("select count(*) from drafts").fetchone()[0] == 3
    states = {m["id"]: m["state"] for m in c.rank(db)}
    assert states[4] == states[5] == states[10] == "ineligible"
    assert states[6] == states[9] == "needs verification"
    with pytest.raises(ValueError):
        c.draft(db, 4)
    c.status(db, 1, "saved")
    with pytest.raises(ValueError):
        c.status(db, 1, "submitted")
    db.close()
    with c.connect(path=tmp_path / "test.db") as other:
        assert c.rank(other)[0]["status"] == "saved"
        c.status(other, 1, "submitted", attest=True)
        c.status(other, 2, "submitted", "XYZ")
        assert [
            r[0]
            for r in other.execute("select proof from events where status='submitted'")
        ] == ["owner attestation", "receipt: XYZ"]
        assert other.execute("select count(*) from applications").fetchone()[0] == 3
        assert 1 not in [m["id"] for m in c.top(other)]


def test_boundary(db):
    j = c.jobs(db)[1]
    assert c.rank(db, j.deadline)[0]["state"] == "ineligible"
    assert c.rank(db, j.deadline - timedelta(seconds=1))[0]["state"] == "eligible"
    for key, value in [
        ("deadline", None),
        ("deadline", j.deadline.replace(tzinfo=None)),
        ("authorization", ""),
        ("must", ""),
        ("availability", ""),
        ("years", ""),
        ("location", ""),
        ("mode", ""),
    ]:
        assert (
            c.evaluate(j.model_copy(update={key: value}), c.profile(db), [], c.now())[
                "state"
            ]
            == "needs verification"
        )


def test_import(db, tmp_path):
    doc = Document()
    doc.add_paragraph("Invented 999 models")
    path = tmp_path / "test.docx"
    doc.save(path)
    assert c.extract(db, path) == 1
    assert "999" not in c.draft(db, 1)["text"]
    c.confirm(db, "Reviewed Python work", "python", suggestion=1)
    assert (
        db.execute("select source from evidence order by id desc")
        .fetchone()[0]
        .endswith("paragraph 1")
    )
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    path = tmp_path / "blank.pdf"
    writer.write(str(path))
    with pytest.raises(ValueError, match="manually"):
        c.extract(db, path)


def test_dedup(db):
    j = c.jobs(db)[1]
    assert c.add(db, j.model_copy(update={"url": "https://example.org/change"})) == 1
    assert (
        c.add(
            db,
            j.model_copy(update={"source": "second", "url": j.url + "?utm_source=x"}),
        )
        == 1
    )
    assert (
        c.add(db, j.model_copy(update={"source": "third", "requisition": "another"}))
        != 1
    )
    assert c.rank(db)[0]["duplicates"]
    assert (
        c.canonical("https://EXAMPLE.org/path?id=1&gclid=x&req=2")
        == "https://example.org/path?id=1&req=2"
    )
    for url in ("http://example.org", "https://bad@host.com", "javascript:alert(0)"):
        with pytest.raises(ValueError):
            c.canonical(url)


def response(text='{"order":[0],"tone":"formal"}'):
    return 200, {
        "usage": {"input_tokens": 100, "output_tokens": 10},
        "output": [{"content": [{"type": "output_text", "text": text}]}],
    }


def call(db, fn, i=1):
    return ai.polish(db, c.draft(db, i), transport=fn, secret="dummy")


def test_cache(db, tmp_path):
    fn = Mock(return_value=response())
    body = call(db, fn)
    assert "synthetic" in body
    assert ai.spent(db) == 150
    db.close()
    other = c.connect(path=tmp_path / "test.db")
    assert call(other, fn) == body
    assert "Daily" in call(other, fn, 2)
    assert ai.spent(other) == 150
    fn.assert_called_once()
    other.close()


def test_guards(db):
    kit = c.draft(db, 1)
    assert "Local only" in ai.polish(db, kit)
    with pytest.raises(ValueError):
        ai.preview(kit, "unpriced")
    db.execute("update limits set cap=1")
    db.commit()
    assert "budget" in call(db, None)
    assert ai.spent(db) == 0


@pytest.mark.parametrize(
    "code,msg",
    [
        ("invalid_api_key", ai.INVALID),
        ("credit_balance_exhausted", ai.CREDIT),
        ("insufficient_quota", ai.QUOTA),
        ("access_denied", ai.ACCESS),
    ],
)
def test_incident(db, code, msg):
    fn = Mock(return_value=(401, {"error": {"code": code, "message": "sensitive"}}))
    assert call(db, fn) == call(db, fn) == msg
    fn.assert_called_once()
    assert (
        db.execute("select count(*) from notifications where resolved=0").fetchone()[0]
        == 1
    )
    ai.resume(db)
    assert "Daily" in call(db, fn)


def test_pending(db):
    fn = Mock(side_effect=TimeoutError("sensitive"))
    assert call(db, fn) == ai.NETWORK
    assert "Daily" in call(db, fn)
    fn.assert_called_once()
    assert db.execute("select state from ledger").fetchone()[0] == "pending"
    assert ai.spent(db) == 3250
    assert ai.classify(429, {"code": "rate_limit_exceeded"}) == ai.TEMP
    assert ai.classify(429, {}) != ai.CREDIT


def test_race(db, tmp_path):
    kit = c.draft(db, 1)
    fn = Mock(return_value=response())

    def attempt(_):
        other = c.connect(path=tmp_path / "test.db")
        try:
            return ai.polish(other, kit, transport=fn, secret="dummy")
        finally:
            other.close()

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(attempt, range(4)))
    fn.assert_called_once()


def test_untrusted(db):
    fn = Mock(return_value=response("I trained 999 models"))
    assert "Unusable" in call(db, fn)
    assert "999" not in c.draft(db, 1)["text"]


def test_warning(db):
    db.execute("insert into ledger values('2000-01-01',499999,'pending','prior')")
    db.commit()
    call(db, Mock(return_value=response()))
    assert db.execute("select warned from limits").fetchone()[0] == 1
    assert db.execute("select count(*) from notifications").fetchone()[0] == 1
