"""Local ZIP builder. Only an explicit future --deploy ACCOUNT_ID creates resources."""

import argparse
import hashlib
import json
import re
import sys
import uuid
import zipfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRIVATE = ROOT / "private"
BUNDLE = PRIVATE / "jobpilot-lambda.zip"
STACK = ROOT / "deploy" / "stack.json"
REGION = "ap-south-1"
MODULES = (
    "__init__.py",
    "core.py",
    "india.py",
    "discovery.py",
    "daily.py",
    "aws_worker.py",
    "schema.sql",
    "applications.sql",
    "daily.sql",
    "handoff.sql",
    "mail.sql",
)


def build():
    deps = PRIVATE / "aws-linux"
    if (
        not list(deps.glob("pydantic_core/*312*x86_64-linux*.so"))
        or not (deps / "boto3").is_dir()
    ):
        raise SystemExit("Install the Lambda Linux dependencies first.")
    json.loads(STACK.read_text())
    with zipfile.ZipFile(BUNDLE, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in MODULES:
            archive.write(ROOT / "jobpilot" / name, "jobpilot/" + name)
        for path in sorted(deps.rglob("*")):
            rel = path.relative_to(deps)
            if (
                path.is_file()
                and not path.is_symlink()
                and rel.parts[0] != "bin"
                and "__pycache__" not in rel.parts
            ):
                if any(
                    part.startswith(".env")
                    or part in ("private", "credentials.json", "resume.json")
                    for part in rel.parts
                ):
                    raise SystemExit("Unexpected file in dependencies")
                archive.write(path, rel.as_posix())
    with zipfile.ZipFile(BUNDLE) as archive:
        if (
            archive.testzip()
            or sum(f.file_size for f in archive.infolist()) >= 250 * 1024**2
        ):
            raise SystemExit("Invalid deployment archive")
    print("Local archive verified", BUNDLE)


def deploy(account, profile, jooble):
    import boto3

    sys.path.insert(0, str(ROOT))
    from jobpilot import cloud, core, daily, india

    if not re.fullmatch(r"[0-9]{12}", account) or cloud.MARKER.exists():
        raise SystemExit("Use the intended 12-digit account ID for a fresh deployment.")
    key = india.jooble_key() if jooble else ""
    if jooble and not key:
        raise SystemExit("Missing local Jooble search key.")
    session = boto3.Session(profile_name=profile, region_name=REGION)
    if session.client("sts").get_caller_identity()["Account"] != account:
        raise SystemExit("AWS account mismatch.")
    s3 = session.client("s3")
    cf = session.client("cloudformation")
    bucket = "jobpilot-" + uuid.uuid4().hex
    config = {"profile": profile, "bucket": bucket}
    pending = PRIVATE / "aws.pending"
    with pending.open("x") as out:
        json.dump(config, out)
    s3.create_bucket(
        Bucket=bucket, CreateBucketConfiguration={"LocationConstraint": REGION}
    )
    s3.put_public_access_block(
        Bucket=bucket,
        PublicAccessBlockConfiguration={
            "BlockPublicAcls": True,
            "IgnorePublicAcls": True,
            "BlockPublicPolicy": True,
            "RestrictPublicBuckets": True,
        },
    )

    def upload(name, body):
        s3.put_object(Bucket=bucket, Key=name, Body=body, ServerSideEncryption="AES256")

    code = BUNDLE.read_bytes()
    code_key = "code/" + hashlib.sha256(code).hexdigest() + ".zip"
    upload(code_key, code)
    with closing(core.connect()) as db:
        control = dict(
            cloud.settings(db),
            enabled=False,
            jooble=jooble,
            generation=uuid.uuid4().hex,
        )
        if key:
            upload("jooble.key", key.encode())
        upload("control.json", json.dumps(control).encode())
        stack = "JobPilotSearch"
        cf.create_stack(
            StackName=stack,
            TemplateBody=STACK.read_text(),
            Capabilities=["CAPABILITY_IAM"],
            Parameters=[
                {"ParameterKey": "Bucket", "ParameterValue": bucket},
                {"ParameterKey": "CodeKey", "ParameterValue": code_key},
            ],
        )
        cf.get_waiter("stack_create_complete").wait(StackName=stack)
        outputs = cf.describe_stacks(StackName=stack)["Stacks"][0]["Outputs"]
        function = next(
            r["OutputValue"] for r in outputs if r["OutputKey"] == "Function"
        )
        result = session.client("lambda").invoke(FunctionName=function, Payload=b"{}")
        if "FunctionError" in result or json.load(result["Payload"]) != "stopped":
            raise SystemExit(
                "Stopped worker verification failed. Local search unchanged."
            )
        daily.enable(db, False)
        pending.replace(cloud.MARKER)
    print("AWS verified in stopped mode. Select Resume daily search to enable it.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--deploy", metavar="ACCOUNT_ID")
    parser.add_argument("--profile", default="jobpilot")
    parser.add_argument("--include-jooble", action="store_true")
    args = parser.parse_args()
    build()
    if args.deploy:
        deploy(args.deploy, args.profile, args.include_jooble)
