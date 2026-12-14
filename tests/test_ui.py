from streamlit.testing.v1 import AppTest

from jobpilot import core


def test_navigation_and_import(monkeypatch, tmp_path):
    connect = core.connect

    def isolated(sample):
        return connect(path=tmp_path / f"{sample}.sqlite")

    monkeypatch.setattr(core, "connect", isolated)
    app = AppTest.from_file(str(core.ROOT / "app.py"), default_timeout=20).run()
    assert not app.exception
    assert app.radio[0].value == "Private"
    app.radio[0].set_value("Demo").run()
    for page in ("Profile", "Listings", "Application", "Alerts", "Budget", "Matches"):
        app.radio[1].set_value(page).run()
        assert not app.exception
    app.radio[0].set_value("Private").run()
    assert not app.exception
    assert not app.get("progress")
    app.radio[1].set_value("Listings").run()
    data = (core.ROOT / "fixtures/jobs.csv").read_bytes()
    app.file_uploader[0].set_value(("jobs.csv", data, "text/csv")).run()
    app.button[0].click().run()
    assert not app.exception and app.success
    db = isolated(False)
    assert len(core.jobs(db)) == 10
    assert not core.top(db)
    db.close()
