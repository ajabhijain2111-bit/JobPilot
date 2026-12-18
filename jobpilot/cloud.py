"""Local AWS controls and import. Never transfer the owner DB."""

import gzip
import json
import uuid

from . import core

MARKER = core.ROOT / "private" / "aws.enabled"
ACTIONS = {"status", "stop", "resume", "sync", "configure"}


def settings(db):
    p = core.profile(db)
    return {
        "profile": p.model_dump(include={"modes", "paid_only", "part_time_only"}),
        "boards": [
            list(r)
            for r in db.execute("select provider,token,company,enabled from boards")
        ],
    }


def client():
    import boto3
    from botocore.config import Config

    config = json.loads(MARKER.read_text(encoding="utf8"))
    session = boto3.Session(profile_name=config["profile"], region_name="ap-south-1")
    return session.client(
        "s3",
        config=Config(connect_timeout=5, read_timeout=12, retries={"max_attempts": 1}),
    ), config["bucket"]


def remote(action, payload=None):
    if action not in ACTIONS:
        raise ValueError("Invalid action")
    try:
        s3, bucket = client()
        response = s3.get_object(Bucket=bucket, Key="control.json")
        control = json.loads(response["Body"].read())
        if action in ("stop", "resume", "configure"):
            if action == "configure":
                if control["enabled"]:
                    raise ValueError()
                control.update(payload)
            else:
                control["enabled"] = action == "resume"
            control["generation"] = uuid.uuid4().hex
            s3.put_object(
                Bucket=bucket,
                Key="control.json",
                Body=json.dumps(control).encode(),
                IfMatch=response["ETag"],
            )
        result = {
            "enabled": control["enabled"],
            "last": None,
            "jooble": control["jooble"],
        }
        if action == "sync":
            result["jobs"] = []
        if action in ("status", "sync"):
            pages = s3.get_paginator("list_objects_v2").paginate(
                Bucket=bucket, Prefix="results/"
            )
            keys = sorted(
                obj["Key"]
                for page in pages
                for obj in page.get("Contents", [])
                if obj["Key"].endswith(".json.gz")
            )
            for key in keys if action == "sync" else keys[-1:]:
                if action == "sync" and key.split("/")[-1].removesuffix(".json.gz") in (
                    payload or set()
                ):
                    continue
                body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
                data = json.loads(gzip.decompress(body))
                result["last"] = {"day": data["day"], "state": data["state"]}
                if action == "sync":
                    result["jobs"].extend(
                        dict(row, day=data["day"]) for row in data["jobs"]
                    )
        return result
    except Exception:  # noqa: BLE001 - prevent AWS or provider details in the UI
        raise RuntimeError(
            "Could not confirm AWS status. Check your AWS sign-in and connection, then retry. Stop searches before editing settings."
        ) from None


def merge(db, rows):
    """Bring discovery records home without replacing any local applications."""
    from datetime import date

    added = 0
    with db:
        db.execute("begin immediate")
        db.execute(
            "create table if not exists aws_runs(day text primary key,run integer references searches)"
        )
        for row in rows:
            day = date.fromisoformat(row["day"]).isoformat()
            job = core.Job.model_validate_json(row["data"])
            run = db.execute("select run from aws_runs where day=?", (day,)).fetchone()
            if not run:
                stamp = core.now().isoformat()
                rid = db.execute(
                    "insert into searches(day,started,finished,state,generation) values(?,?,?,'imported',-1)",
                    (day, stamp, stamp),
                ).lastrowid
                db.execute("insert into aws_runs values(?,?)", (day, rid))
            else:
                rid = run[0]
            before = db.execute("select coalesce(max(id),0) from jobs").fetchone()[0]
            jid = core.insert_job(db, job)
            added += int(jid > before)
            db.execute(
                """insert into found values(?,?,?) on conflict(job) do update set last_run=excluded.last_run
            where (select day from searches where id=found.last_run) <= ?""",
                (jid, rid, rid, day),
            )
    return added


def sync(db):
    if db.execute(
        "select 1 from sqlite_master where type='table' and name='aws_runs'"
    ).fetchone():
        known = {r[0] for r in db.execute("select day from aws_runs")}
    else:
        known = set()
    return merge(db, remote("sync", known)["jobs"])
