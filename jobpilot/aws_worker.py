"""Daily Lambda worker. No resume, mailbox, OAI or application data."""

import gzip
import json
import os
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from . import core, daily


def execute(s3, bucket):
    def read(key):
        return s3.get_object(Bucket=bucket, Key=key)["Body"].read()

    initial = json.loads(read("control.json"))
    if initial["enabled"] is not True:
        return "stopped"

    def permitted():
        return initial == json.loads(read("control.json"))

    day = core.now().astimezone(daily.IST).date().isoformat()
    # Conditional create allows a single search per IST date, even with retries.
    try:
        s3.put_object(
            Bucket=bucket, Key=f"runs/{day}", Body=b"started", IfNoneMatch="*"
        )
    except Exception as error:
        if (
            getattr(error, "response", {})
            .get("ResponseMetadata", {})
            .get("HTTPStatusCode")
            == 412
        ):
            return "already started"
        raise

    with (
        TemporaryDirectory() as tmp,
        closing(core.connect(path=Path(tmp) / "search.sqlite")) as db,
    ):
        core.save(db, core.Profile.model_validate(initial["profile"]))
        with db:
            db.execute("delete from boards")
        for provider, token, company, enabled in initial["boards"]:
            daily.configure(db, provider, token, company, enabled)
        daily.enable(db, True)
        if initial["jooble"]:
            os.environ["JOOBLE_IN_API_KEY"] = read("jooble.key").decode()
        try:
            state = daily.check(db, manual=True, permitted=permitted)
        finally:
            os.environ.pop("JOOBLE_IN_API_KEY", None)
        if state == "stopped" or not permitted():
            return "stopped"
        data = {
            "state": state,
            "day": day,
            "jobs": [
                dict(row) for row in db.execute("select data from jobs order by id")
            ],
        }
        encoded = gzip.compress(json.dumps(data).encode())
        s3.put_object(
            Bucket=bucket, Key=f"results/{day}.json.gz", Body=encoded, IfNoneMatch="*"
        )
        return state


def handler(event, context):
    import boto3

    try:
        return execute(boto3.client("s3"), os.environ["BUCKET"])
    except Exception:  # noqa: BLE001 - exclude provider details from Lambda errors
        raise RuntimeError(
            "Daily search failed. Check worker permissions, provider access and run status."
        ) from None
