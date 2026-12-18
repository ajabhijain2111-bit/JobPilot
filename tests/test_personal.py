import base64
from io import BytesIO

from pypdf import PdfReader

from jobpilot import core, personal, resumes


def test_bundle_restricts_projects_and_preserves_prior_sends(tmp_path):
    profile = resumes.load(core.ROOT / "fixtures/resume.example.json")
    profile.projects["excluded"] = profile.projects["api"].model_copy(
        update={"verified": False}
    )
    db = core.connect(path=tmp_path / "private.sqlite")
    job = core.Job(
        title="Backend intern",
        company="Example",
        source="lever/abc",
        posting="1",
        url="https://example.org/jobs/1",
    )
    number = core.add(db, job)
    core.status(db, number, "submitted", "proof")
    data = personal.build(db, profile, "x" * 40)
    assert data["previous"] == [["lever/abc/1", "Example", "Backend intern", job.url]]
    assert "excluded" not in data["projects"]
    assert all("excluded" not in key for key in data["variants"])
    doc = PdfReader(BytesIO(base64.b64decode(data["variants"]["api"])))
    assert len(doc.pages) == 1 and profile.name in doc.pages[0].extract_text()
    db.close()
