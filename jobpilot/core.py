import csv
import json
import re
import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import unquote_plus, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, HttpUrl, field_validator

ROOT = Path(__file__).resolve().parent.parent


def now():
    return datetime.now(UTC)


def connect(demo=False, path=None):
    path = path or ROOT / "private" / ("sample.sqlite" if demo else "owner.sqlite")
    path.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    if db.execute("pragma user_version").fetchone()[0] == 0:
        db.executescript(Path(__file__).with_name("schema.sql").read_text())
    if db.execute("pragma user_version").fetchone()[0] == 1:
        db.executescript(Path(__file__).with_name("mail.sql").read_text())
    if db.execute("pragma user_version").fetchone()[0] == 2:
        db.executescript(Path(__file__).with_name("handoff.sql").read_text())
    if db.execute("pragma user_version").fetchone()[0] == 3:
        db.executescript(Path(__file__).with_name("daily.sql").read_text())
    if db.execute("pragma user_version").fetchone()[0] == 4:
        db.executescript(Path(__file__).with_name("applications.sql").read_text())
    return db


def canonical(url):
    if not url:
        return None
    if re.search(r"[\s\\\x00-\x1f]", url):
        raise ValueError("Invalid URL")
    parsed = HttpUrl(url)
    u = urlsplit(url)
    if (
        parsed.scheme != "https"
        or "@" in u.netloc
        or not u.hostname
        or "." not in u.hostname
    ):
        raise ValueError("Use an official HTTPS link without credentials")

    def keep(pair):
        k = unquote_plus(pair.partition("=")[0]).lower()
        return not k.startswith("utm_") and k not in {"gclid", "fbclid", "msclkid"}

    return urlunsplit(
        (
            "https",
            u.netloc.lower().removesuffix(":443"),
            u.path or "/",
            "&".join(p for p in u.query.split("&") if keep(p)),
            u.fragment,
        )
    )


class Data(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Profile(Data):
    year: int | None = None
    locations: str = "India"
    modes: str = "remote|onsite|hybrid"
    roles: str = "internship"
    cutoff: int = 50
    paid_only: bool = False
    part_time_only: bool = False

    @field_validator("cutoff")
    @classmethod
    def valid(cls, v):
        if not 0 <= v <= 100:
            raise ValueError("Invalid cutoff")
        return v


class Job(Data):
    title: str
    company: str
    description: str = ""
    location: str = ""
    location_label: str = ""
    listing_url: str = ""
    posted: date | None = None
    deadline: datetime | None = None
    role: str = ""
    source: str = ""
    posting: str = ""
    requisition: str = ""
    url: str = ""
    years: str = ""
    mode: str = ""
    required: str = ""
    preferred: str = ""
    availability: Literal["yes", "no", ""] = ""
    paid: Literal["yes", "no", ""] = ""
    part_time: Literal["yes", "no", ""] = ""
    hours: Literal["yes", "no", ""] = ""
    duration: Literal["yes", "no", ""] = ""
    remote_allowed: Literal["yes", "no", ""] = ""
    authorization: Literal["yes", "no", ""] = ""
    must: Literal["yes", "no", ""] = ""
    open: Literal["yes", "no", ""] = ""

    @field_validator("title", "company")
    @classmethod
    def present(cls, v):
        if not v:
            raise ValueError("Missing title/company")
        return v

    @field_validator("deadline", mode="before")
    @classmethod
    def time_known(cls, v):
        if isinstance(v, str) and not re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}", v):
            raise ValueError("Enter a deadline time or leave blank")
        return v

    @field_validator("url", "listing_url")
    @classmethod
    def check(cls, v):
        canonical(v)
        return v


def tags(value):
    return {s.strip().casefold() for s in value.split("|") if s.strip()}


def profile(db):
    row = db.execute("select data from profile").fetchone()
    return Profile.model_validate_json(row[0]) if row else Profile()


def save(db, p):
    with db:
        db.execute("insert or replace into profile values(1,?)", (p.model_dump_json(),))


def confirm(db, body, skills, project=False, suggestion=None, source="manual"):
    if not body.strip() or not tags(skills):
        raise ValueError("Enter evidence and tags")
    with db:
        if suggestion:
            row = db.execute(
                "select source from suggestions where id=?", (suggestion,)
            ).fetchone()
            if not row:
                raise ValueError("Review item missing")
            source = row[0]
            db.execute("delete from suggestions where id=?", (suggestion,))
        db.execute(
            "insert into evidence(source,body,tags,project) values(?,?,?,?)",
            (source, body.strip(), skills, int(project)),
        )


def extract(db, path):
    from docx import Document
    from pypdf import PdfReader

    if not path.is_file() or path.stat().st_size > 10_000_000:
        raise ValueError("Choose a file under 10 MB")
    try:
        if path.suffix.lower() == ".pdf":
            parts = [
                (f"page {i}", page.extract_text())
                for i, page in enumerate(PdfReader(path).pages, 1)
            ]
        elif path.suffix.lower() == ".docx":
            doc = Document(path)
            parts = [
                (f"paragraph {i}", p.text) for i, p in enumerate(doc.paragraphs, 1)
            ]
            parts.extend(
                (f"table {i}", c.text)
                for i, t in enumerate(doc.tables, 1)
                for r in t.rows
                for c in r.cells
            )
        else:
            raise ValueError()
    except Exception:  # noqa: BLE001 - document parsers may expose private text
        raise ValueError("Cannot read document. Enter evidence manually.") from None
    rows = [
        (path.name + " / " + ref, line.strip())
        for ref, part in parts
        for line in (part or "").splitlines()
        if line.strip()
    ]
    if not rows:
        raise ValueError(
            "No text extracted. Scanned document? Enter evidence manually."
        )
    with db:
        db.executemany("insert into suggestions(source,body) values(?,?)", rows)
    return len(rows)


def jobs(db):
    return {
        r["id"]: Job.model_validate_json(r["data"])
        for r in db.execute("select * from jobs")
    }


def possible(a, b):
    return a.company.casefold() == b.company.casefold() and (
        a.title.casefold() == b.title.casefold()
        or bool(a.requisition and a.requisition == b.requisition)
        or bool(a.url and canonical(a.url) == canonical(b.url))
    )


def prior_application(db, job_id):
    """Block a repeated handoff even if a second platform uses its own posting ID."""
    items = jobs(db)
    j = items[job_id]
    candidates = db.execute("""select job from events where status in ('submitted','employer replied')
        union select job from handoffs where phase in ('started','uncertain','submitted')""")
    for (other,) in candidates:
        if job_id == other:
            continue
        previous = items[other]
        if (
            j.requisition
            and previous.requisition
            and j.requisition != previous.requisition
        ):
            continue
        if possible(j, previous) or (
            j.url and canonical(j.url) == canonical(previous.url)
        ):
            return other
    return None


def add(db, j):
    with db:
        db.execute("begin immediate")
        return insert_job(db, j)


def insert_job(db, j):
    """Add a canonical job inside a transaction held by the caller."""
    url = canonical(j.url)
    if j.source and j.posting:
        row = db.execute(
            "select job from sources where source=? and posting=?",
            (j.source, j.posting),
        ).fetchone()
        if row:
            known = Job.model_validate_json(
                db.execute("select data from jobs where id=?", (row[0],)).fetchone()[0]
            )
            if (
                known.requisition
                and j.requisition
                and known.requisition != j.requisition
            ):
                raise ValueError(
                    "Posting ID conflicts with an existing requisition. Review the source and posting ID."
                )
            return row[0]
    key = None
    if j.requisition:
        for row in db.execute("select id,data from jobs"):
            prior = Job.model_validate_json(row["data"])
            if (
                prior.company.casefold() == j.company.casefold()
                and prior.requisition == j.requisition
            ):
                key = row["id"]
                break
    for row in db.execute("select * from jobs where url=?", (url,)):
        old = Job.model_validate_json(row["data"])
        if (
            old.requisition == j.requisition
            and old.company.casefold() == j.company.casefold()
        ):
            key = row["id"]
            break
    if not key:
        key = db.execute(
            "insert into jobs(data,url) values(?,?)", (j.model_dump_json(), url)
        ).lastrowid
    db.execute(
        "insert into sources(job,source,posting,original,received) values(?,?,?,?,?)",
        (
            key,
            j.source,
            j.posting if j.source and j.posting else None,
            j.model_dump_json(),
            now().isoformat(),
        ),
    )
    return key


def import_csv(db, path):
    if path.suffix.lower() != ".csv" or not path.is_file():
        raise ValueError("Choose a CSV file")
    with path.open(encoding="utf-8-sig", newline="") as f:
        items = [
            Job(**{k: v for k, v in row.items() if v}) for row in csv.DictReader(f)
        ]
    return [add(db, j) for j in items]


def evaluate(j, p, ev, at):
    fail = []
    review = []
    for name, v, allowed in [
        ("graduation", str(p.year or ""), j.years),
        ("location", j.location, p.locations),
        ("mode", j.mode, p.modes),
        ("role", j.role, p.roles),
    ]:
        if not tags(v) or not tags(allowed):
            review.append(name)
        elif not tags(v) & tags(allowed):
            fail.append(name)
    checks = ["availability", "hours", "duration", "authorization", "must", "open"]
    if p.paid_only:
        checks.append("paid")
    if p.part_time_only:
        checks.append("part_time")
    if "remote" in tags(j.mode):
        checks.append("remote_allowed")
    for field in checks:
        v = getattr(j, field)
        if not v:
            review.append(field)
        elif v == "no":
            fail.append(field)
    if not j.deadline or not j.deadline.tzinfo:
        review.append("deadline or timezone")
    elif j.deadline <= at:
        fail.append("deadline passed")
    if not j.url:
        review.append("official link")
    req, pref = tags(j.required), tags(j.preferred)
    if not req:
        review.append("required skills")
    supported = set()
    relevant = []
    for e in ev:
        hit = tags(e["tags"]) & (req | pref)
        if hit:
            supported.update(hit)
            relevant.append((len(hit & req), e["project"], e["id"]))
    ids = [i for _, _, i in sorted(relevant, reverse=True)]
    points = [
        round(60 * len(req & supported) / max(1, len(req))),
        25 if any(n and project for n, project, _ in relevant) else 0,
        round(15 * len(pref & supported) / max(1, len(pref))),
    ]
    return {
        "state": "ineligible"
        if fail
        else "needs verification"
        if review
        else "eligible",
        "failed": fail,
        "unknown": review,
        "score": sum(points),
        "points": points,
        "evidence": ids,
        "gaps": sorted((req | pref) - supported),
        "matched": sorted(supported),
    }


def rank(db, at=None):
    at = at or now()
    p = profile(db)
    ev = list(db.execute("select * from evidence"))
    alljobs = jobs(db)
    results = []
    with db:
        for i, j in alljobs.items():
            m = evaluate(j, p, ev, at)
            m.update(
                id=i,
                title=j.title,
                company=j.company,
                duplicates=[k for k, b in alljobs.items() if k != i and possible(j, b)],
            )
            row = db.execute(
                "select status from applications where job=?", (i,)
            ).fetchone()
            m["status"] = row[0] if row else "untracked"
            m["actionable"] = (
                m["state"] == "eligible"
                and m["score"] >= p.cutoff
                and m["status"]
                not in ("closed", "submitted", "employer replied", "needs-input")
                and not submitted(db, i)
            )
            db.execute(
                "insert or replace into matches values(?,?,?)",
                (i, json.dumps(m), at.isoformat()),
            )
            results.append(m)
    return sorted(results, key=lambda m: (-m["score"], m["id"]))


def top(db):
    return [m for m in rank(db) if m["actionable"]][:3]


STATES = [
    "shortlist",
    "drafted",
    "ready for manual submission",
    "saved",
    "submitted",
    "employer replied",
    "closed",
    "needs-input",
]


def submission_proof(receipt="", attest=False):
    if receipt.strip():
        return "receipt: " + receipt.strip()
    if attest is True:
        return "owner attestation"
    raise ValueError("Receipt or explicit attestation required")


def submitted(db, i):
    return bool(
        db.execute(
            "select 1 from events where job=? and status in ('submitted','employer replied') limit 1",
            (i,),
        ).fetchone()
    )


def record_event(db, i, state, proof):
    """Caller owns the transaction, including any associated handoff update."""
    db.execute("insert or replace into applications values(?,?)", (i, state))
    db.execute(
        "insert into events(job,status,proof,created) values(?,?,?,?)",
        (i, state, proof, now().isoformat()),
    )


def status(db, i, state, receipt="", attest=False):
    if state not in STATES or i not in jobs(db):
        raise ValueError("Unknown job or status")
    proof = submission_proof(receipt, attest) if state == "submitted" else ""
    with db:
        db.execute("begin immediate")
        if db.execute(
            "select 1 from handoffs where job=? and phase in ('started','uncertain')",
            (i,),
        ).fetchone():
            raise ValueError("Reconcile the open handoff in Application first.")
        if submitted(db, i) and state not in ("employer replied", "closed"):
            raise ValueError("Submission already recorded for this job.")
        if state == "submitted" and (other := prior_application(db, i)):
            raise ValueError(
                f"Check possible previous submission #{other} and verify distinct requisition IDs first."
            )
        db.execute(
            "update handoffs set phase='invalidated',updated=? where job=? and phase='approved'",
            (now().isoformat(), i),
        )
        record_event(db, i, state, proof)


def current_kit(db, i):
    """Rebuild without committing so an approval can verify it under a write lock."""
    j = jobs(db).get(i)
    if not j:
        raise ValueError("Unknown job")
    m = evaluate(j, profile(db), list(db.execute("select * from evidence")), now())
    row = db.execute("select status from applications where job=?", (i,)).fetchone()
    state = row[0] if row else "untracked"
    if m["state"] != "eligible" or state == "closed":
        raise ValueError("Resolve eligibility and closure first")
    ev = [
        dict(db.execute("select * from evidence where id=?", (k,)).fetchone())
        for k in m["evidence"]
    ]
    kit = {
        "job": j.model_dump(mode="json"),
        "bullet_order": ev,
        "missing": m["gaps"] + ["Check portal questions"],
        "link": j.url,
        "text": f"Dear hiring team,\n\nI’m applying for {j.title} at {j.company}.\n"
        + "\n".join(e["body"] for e in ev[:3])
        + "\n\nThank you for your consideration.",
    }
    return kit, state


def draft(db, i, *, persist=True):
    kit, state = current_kit(db, i)
    if not persist:
        return kit
    with db:
        db.execute(
            "insert into drafts(job,kit,created) values(?,?,?) on conflict(job,kit) do update set created=excluded.created",
            (i, json.dumps(kit), now().isoformat()),
        )
    if state == "untracked":
        status(db, i, "shortlist")
    if state in ("untracked", "shortlist"):
        status(db, i, "drafted")
    return kit


def demo(db):
    data = json.loads((ROOT / "fixtures/profile.json").read_text())
    if not db.execute("select 1 from profile").fetchone():
        save(db, Profile(**data["profile"]))
        for item in data["evidence"]:
            confirm(db, **item, source="synthetic")
    import_csv(db, ROOT / "fixtures/jobs.csv")
    return [draft(db, m["id"]) for m in top(db)]
