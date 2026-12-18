import csv

import pytest

from jobpilot import core, sheet_csv


def test_sheet_import_replay_and_rollback(tmp_path):
    db = core.connect(path=tmp_path / "sheet.sqlite")
    path = tmp_path / "list.csv"
    row = [
        "2026-12-18",
        "Example",
        "Remote AI Intern",
        "India",
        "Check amount",
        "Check hours",
        "jooble/in",
        "https://example.org/post/1",
        "123",
        "Remote internship",
    ]

    def save(*rows):
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows([sheet_csv.HEADER, *rows])

    save(row, [*row[:7], "javascript:invalid", "2", ""])
    with pytest.raises(ValueError):
        sheet_csv.import_listings(db, path)
    assert not core.jobs(db)
    save(row, row)
    assert sheet_csv.import_listings(db, path).startswith("1 new")
    job = core.jobs(db)[1]
    assert job.listing_url == row[7] and not job.remote_allowed and not job.paid
    core.status(db, 1, "submitted", "proof")
    assert sheet_csv.import_listings(db, path).startswith("0 new")
    assert core.submitted(db, 1)
    assert db.execute("select count(*) from found").fetchone()[0] == 1
    db.close()
