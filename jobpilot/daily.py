"""Durable, pausable India-only discovery for the private database."""

import argparse
from datetime import timedelta
from zoneinfo import ZoneInfo

from . import core, india

IST = ZoneInfo("Asia/Kolkata")


def control(db):
    return db.execute("select * from daily_control").fetchone()


def enable(db, value):
    with db:
        db.execute("begin immediate")
        db.execute(
            "update daily_control set enabled=?,generation=generation+1 where enabled<>?",
            (int(value), int(value)),
        )
        if not value:
            db.execute(
                "update searches set state='paused',finished=? where state='running'",
                (core.now().isoformat(),),
            )


def configure(db, provider, token, company, active=True):
    if (
        provider not in india.PROVIDERS
        or not india.valid_token(token)
        or not company.strip()
    ):
        raise ValueError("Enter a provider, board identifier and company.")
    with db:
        db.execute(
            """insert into boards values(?,?,?,?) on conflict(provider,token)
        do update set company=excluded.company,enabled=excluded.enabled""",
            (provider, token, company.strip(), int(active)),
        )


def start(db, manual):
    now = core.now()
    local = now.astimezone(IST)
    day = local.date().isoformat()
    with db:
        db.execute("begin immediate")
        settings = control(db)
        if not settings["enabled"]:
            return "paused"
        db.execute(
            "update searches set state='interrupted',finished=? where state='running' and started<?",
            (now.isoformat(), (now - timedelta(minutes=45)).isoformat()),
        )
        if db.execute("select 1 from searches where state='running'").fetchone():
            return "already running"
        if not manual:
            if local.hour < 9:
                return "scheduled for 09:00 IST"
            if db.execute(
                "select 1 from searches where day=? and state in ('complete','partial','failed')",
                (day,),
            ).fetchone():
                return "already checked today"
        return db.execute(
            "insert into searches(day,started,state,generation) values(?,?,'running',?)",
            (day, now.isoformat(), settings["generation"]),
        ).lastrowid


def active(db, run):
    return bool(
        db.execute(
            """select 1 from searches s join daily_control c on s.generation=c.generation
        where s.id=? and s.state='running' and c.enabled=1""",
            (run,),
        ).fetchone()
    )


def store_results(db, run, name, items, status):
    with db:
        db.execute("begin immediate")
        if not active(db, run):
            return
        added = 0
        for j in items:
            before = db.execute("select coalesce(max(id),0) from jobs").fetchone()[0]
            try:
                job = core.insert_job(db, j)
            except ValueError:
                status = "Review conflicting posting ID"
                continue
            added += int(job > before)
            db.execute(
                """insert into found values(?,?,?) on conflict(job) do update set last_run=excluded.last_run""",
                (job, run, run),
            )
        db.execute(
            "insert into search_results values(?,?,?,?,?)",
            (run, name, len(items), added, status),
        )


def check(db, manual=False, permitted=None):
    run = start(db, manual)
    if isinstance(run, str):
        return run
    tasks = [
        (r["provider"] + "/" + r["token"], tuple(r))
        for r in db.execute("select provider,token,company from boards where enabled=1")
    ]
    profile = core.profile(db)
    remote_only = core.tags(profile.modes) == {"remote"}
    if india.jooble_key():
        prefix = "remote " if remote_only else ""
        if profile.part_time_only:
            prefix += "part time "
        tasks.extend(("jooble/" + prefix + q, None) for q in india.QUERIES)
    jooble_failed = False
    for name, params in tasks:
        if not active(db, run) or (permitted is not None and not permitted()):
            return "stopped"
        if not params and jooble_failed:
            continue
        try:
            items = (
                india.board_jobs(*params)
                if params
                else india.jooble(db, name.split("/", 1)[1])
            )
        except (ValueError, OSError):
            if not params:
                jooble_failed = True
            store_results(
                db, run, name, [], "Unavailable · check access, board name or quota"
            )
        else:
            items = [j for j in items if india.fits_search(j, profile)]
            store_results(db, run, name, items, "OK")
    with db:
        db.execute("begin immediate")
        if not active(db, run):
            return "stopped"
        ok = db.execute(
            "select count(*) from search_results where run=? and status='OK'", (run,)
        ).fetchone()[0]
        state = "failed" if not ok else "complete" if ok == len(tasks) else "partial"
        db.execute(
            "update searches set finished=?,state=? where id=?",
            (core.now().isoformat(), state, run),
        )
    return state


def main():
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["tick", "now", "pause", "resume", "status"])
    args = p.parse_args()
    db = core.connect()
    try:
        from . import cloud

        if cloud.MARKER.exists():
            if args.command in ("tick", "now"):
                print("New AWS listings:", cloud.sync(db))
            else:
                print(cloud.remote("stop" if args.command == "pause" else args.command))
            return
        if args.command == "pause":
            enable(db, False)
        if args.command == "resume":
            enable(db, True)
        if args.command in ("now", "tick", "resume"):
            print(check(db, manual=args.command == "now"))
        else:
            print("enabled" if control(db)["enabled"] else "paused")
            for r in db.execute("select * from searches order by id desc limit 3"):
                print(dict(r))
            for r in db.execute(
                "select * from search_results where run=(select max(id) from searches)"
            ):
                print(dict(r))
    finally:
        db.close()


if __name__ == "__main__":
    main()
