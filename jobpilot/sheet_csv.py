"""Import only unverified job leads from a JobPilot Listings export."""

import csv
import re
from datetime import date

from . import core

HEADER = [
    "Found (IST)",
    "Company",
    "Role",
    "Location",
    "Pay",
    "Schedule",
    "Source",
    "Listing URL",
    "Posting ID",
    "Summary",
]


def import_listings(db, path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        if next(reader, None) != HEADER:
            return core.import_csv(db, path)
        with db:
            db.execute("begin immediate")
            added = 0
            runs = {}
            for row in reader:
                if not any(row):
                    continue
                day, company, title, location, _, _, source, link, posting, summary = (
                    row
                )
                day = date.fromisoformat(day).isoformat()
                if (
                    not posting
                    or not re.fullmatch(
                        r"(?:jooble/in|(?:lever|greenhouse|ashby)/[\w.-]+)", source
                    )
                    or not link.startswith("https://")
                    or not core.canonical(link)
                ):
                    raise ValueError("Invalid listing identifier or URL.")
                job = core.Job(
                    company=company,
                    title=title,
                    role="internship",
                    location_label=location,
                    source=source,
                    posting=posting,
                    description=summary,
                    **(
                        {"listing_url": link}
                        if source == "jooble/in"
                        else {"url": link}
                    ),
                )
                before = db.execute("select coalesce(max(id),0) from jobs").fetchone()[
                    0
                ]
                jid = core.insert_job(db, job)
                added += int(jid > before)
                if db.execute("select 1 from found where job=?", (jid,)).fetchone():
                    continue
                if day not in runs:
                    stamp = core.now().isoformat()
                    runs[day] = db.execute(
                        "insert into searches(day,started,finished,state,generation) values(?,?,?,'sheet',-1)",
                        (day, stamp, stamp),
                    ).lastrowid
                db.execute(
                    "insert into found values(?,?,?)", (jid, runs[day], runs[day])
                )
        return f"{added} new listings from Google Sheets"
