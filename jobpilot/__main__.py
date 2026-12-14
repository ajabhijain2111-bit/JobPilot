import argparse
import json
from pathlib import Path

from . import core as c


def main():
    p = argparse.ArgumentParser(prog="python -m jobpilot")
    p.add_argument("--demo", action="store_true", help="Use synthetic database")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("demo", "rank", "review", "history"):
        sub.add_parser(name)
    for name in ("profile", "jobs", "preferences", "job"):
        sub.add_parser(name).add_argument("path", type=Path)
    e = sub.add_parser("confirm")
    e.add_argument("body")
    e.add_argument("skills")
    e.add_argument("--project", action="store_true")
    e.add_argument("--suggestion", type=int)
    sub.add_parser("draft").add_argument("id", type=int)
    s = sub.add_parser("status")
    s.add_argument("id", type=int)
    s.add_argument("state", choices=c.STATES)
    s.add_argument("--receipt", default="")
    s.add_argument("--attest", action="store_true")
    a = p.parse_args()
    db = c.connect(a.demo or a.cmd == "demo")
    try:
        match a.cmd:
            case "demo":
                out = {"kits": c.demo(db), "top": c.top(db)}
            case "rank":
                out = {"top": c.top(db), "all": c.rank(db)}
            case "review":
                out = [dict(r) for r in db.execute("select * from suggestions")]
            case "history":
                out = [dict(r) for r in db.execute("select * from events")]
            case "profile":
                out = c.extract(db, a.path)
            case "preferences":
                out = c.save(
                    db,
                    c.Profile.model_validate_json(a.path.read_text(encoding="utf-8")),
                )
            case "confirm":
                out = c.confirm(db, a.body, a.skills, a.project, a.suggestion)
            case "jobs":
                out = c.import_csv(db, a.path)
            case "job":
                out = c.add(
                    db, c.Job.model_validate_json(a.path.read_text(encoding="utf-8"))
                )
            case "draft":
                out = c.draft(db, a.id)
            case "status":
                out = c.status(db, a.id, a.state, a.receipt, a.attest)
        print(json.dumps(out, indent=2) if out is not None else "Recorded")
    except (ValueError, OSError) as exc:
        p.error(
            "Check input fields and file format."
            if hasattr(exc, "errors")
            else str(exc)
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
