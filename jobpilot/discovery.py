"""On-demand public GETs. No account credentials, redirects or listing submissions."""

import argparse
import base64
import html
import json
import re
import time

import requests
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

from . import core

BOARD = "https://boards-api.greenhouse.io/v1/boards/"
LEVER = "https://api.lever.co/v0/postings/"
ASHBY = "https://api.ashbyhq.com/posting-api/job-board/"
REPOS = "https://api.github.com/repos/"
MAX_BYTES = 12_000_000
INTERNSHIP = re.compile(r"\b(?:interns?|internships?)\b", re.IGNORECASE)
REGION = re.compile(
    r"\b(?:india|remote|worldwide|global|bengaluru|bangalore|hyderabad|chennai|delhi|noida|gurugram|gurgaon|mumbai|pune|nagpur|kolkata|ahmedabad|kochi)\b",
    re.IGNORECASE,
)


def read(url, *, optional=False):
    if not url.startswith((BOARD, REPOS, LEVER, ASHBY)):
        raise ValueError("Unsupported public endpoint.")
    with requests.Session() as session:
        session.trust_env = False  # Avoid ambient .netrc credentials.
        for attempt in range(3):
            try:
                with session.get(
                    url,
                    headers={
                        "Accept": "application/json",
                        "User-Agent": "JobPilot-local/0.2",
                    },
                    timeout=(5, 15),
                    allow_redirects=False,
                    stream=True,
                ) as r:
                    if r.status_code == 404:
                        if optional:
                            return None
                        raise ValueError(
                            "Public source unavailable. Check its name and visibility."
                        )
                    if r.status_code in (403, 429) or "Retry-After" in r.headers:
                        raise ValueError(
                            "Access restricted or rate limited. Wait before trying again."
                        )
                    if r.status_code == 200:
                        buf = bytearray()
                        for block in r.iter_content(65536):
                            buf.extend(block)
                            if len(buf) > MAX_BYTES:
                                raise ValueError("Public response too large.")
                        try:
                            data = json.loads(buf)
                        except (ValueError, RecursionError):
                            raise ValueError("Invalid public response.") from None
                        if url.startswith(LEVER) and isinstance(data, list):
                            return {"jobs": data}
                        if not isinstance(data, dict):
                            raise ValueError("Expected a public object.")
                        return data
                    if r.status_code not in (500, 502, 503, 504):
                        break
            except (requests.ConnectionError, requests.Timeout):
                pass
            except requests.RequestException:
                break
            if attempt < 2:
                time.sleep(2**attempt)
    raise ValueError("Public source unavailable. Try again later.")


class Posting(BaseModel):
    id: int = Field(gt=0, strict=True)
    title: str = Field(min_length=1, max_length=500)
    content: str | None = None
    location: dict | None = None
    requisition_id: str | int | None = None
    absolute_url: str


class Board(BaseModel):
    jobs: list[core.Job]
    skipped: int
    fetched: str


class Feed(BaseModel):
    jobs: list


def greenhouse(token, company):
    token = token.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", token) or not company.strip():
        raise ValueError("Enter a board token and the company's name.")
    result = read(BOARD + token + "/jobs?content=true")
    try:
        raw_jobs = Feed.model_validate(result).jobs
    except ValueError:
        raise ValueError("Missing board listings.") from None
    items = []
    skipped = 0
    for raw in raw_jobs:
        if isinstance(raw, dict) and raw.get("internal_job_id", 1) is None:
            skipped += 1
            continue
        try:
            post = Posting.model_validate(raw)
            location = (post.location or {}).get("name") or ""
            if not isinstance(location, str) or not post.absolute_url.strip():
                raise ValueError()
            soup = BeautifulSoup(html.unescape(post.content or ""), "html.parser")
            for node in soup.select("script,style,template,[hidden]"):
                node.decompose()
            body = soup.get_text(" ", strip=True)
            items.append(
                core.Job(
                    title=post.title,
                    company=company,
                    description=body,
                    source="greenhouse/" + token,
                    posting=str(post.id),
                    requisition=str(post.requisition_id)
                    if post.requisition_id is not None
                    else "",
                    role="internship" if INTERNSHIP.search(post.title) else "",
                    location_label=location,
                    url=post.absolute_url,
                )
            )
        except ValueError:
            skipped += 1
    return Board(jobs=items, skipped=skipped, fetched=core.now().isoformat())


def shortlist(board, *, interns=True, region=True, keyword=""):
    return [
        j
        for j in board.jobs
        if (not interns or j.role == "internship")
        and (not region or REGION.search(j.location_label + " " + j.title))
        and keyword.strip().casefold() in (j.title + " " + j.description).casefold()
    ]


class Repository(BaseModel):
    name: str
    description: str
    fork: bool
    languages: list[str]
    excerpt: str
    sha: str
    fetched: str

    @property
    def source(self):
        return f"GitHub https://github.com/{self.name} · README blob {self.sha or 'unavailable'} · retrieved {self.fetched}"


def github(name):
    name = name.strip()
    if not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}", name
    ) or name.split("/")[1] in (".", ".."):
        raise ValueError("Use a public owner/repository name.")
    endpoint = REPOS + name
    repo = read(endpoint)
    if (
        repo.get("private") is not False
        or str(repo.get("full_name")).casefold() != name.casefold()
    ):
        raise ValueError("The selected public repository could not be verified.")
    languages = read(endpoint + "/languages")
    doc = read(endpoint + "/readme", optional=True)
    excerpt = sha = ""
    if doc and doc.get("encoding") == "base64":
        if not re.fullmatch(
            "[a-fA-F0-9]{40,64}", str(doc.get("sha", ""))
        ) or not isinstance(doc.get("content"), str):
            raise ValueError("Invalid README metadata.")
        sha = doc["sha"]
        try:
            excerpt = base64.b64decode(
                "".join(doc["content"].split()), validate=True
            ).decode("utf-8", errors="replace")[:1500]
        except ValueError:
            raise ValueError("Unreadable README.") from None
    return Repository(
        name=name,
        description=str(repo.get("description") or "")[:500],
        fork=bool(repo.get("fork")),
        languages=sorted(languages),
        excerpt=excerpt,
        sha=sha,
        fetched=core.now().isoformat(),
    )


def suggest(db, repo, contribution):
    text = contribution.strip()
    if not text or text in (repo.description, repo.excerpt):
        raise ValueError("Describe your own contribution in your own words.")
    with db:
        db.execute("begin immediate")
        db.execute(
            "insert into suggestions(source,body) select ?,? where not exists(select 1 from suggestions where source=? and body=?)",
            (repo.source, text, repo.source, text),
        )


def main():
    parser = argparse.ArgumentParser(
        description="Preview public sources for the private workspace."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    board = commands.add_parser("greenhouse")
    board.add_argument("token")
    board.add_argument("company")
    board.add_argument("--all", action="store_true")
    board.add_argument("--keyword", default="")
    board.add_argument("--import-id", dest="posting")
    repo = commands.add_parser("github")
    repo.add_argument("name")
    args = parser.parse_args()
    try:
        if args.command == "github":
            print(github(args.name).model_dump_json(indent=2))
            return
        feed = greenhouse(args.token, args.company)
        if args.posting:
            selected = next((j for j in feed.jobs if j.posting == args.posting), None)
            if not selected:
                raise ValueError("Posting unavailable.")
            db = core.connect()
            try:
                print("Review listing", core.add(db, selected))
            finally:
                db.close()
        else:
            print(
                json.dumps(
                    [
                        j.model_dump(mode="json")
                        for j in shortlist(
                            feed,
                            interns=not args.all,
                            region=not args.all,
                            keyword=args.keyword,
                        )
                    ],
                    indent=2,
                )
            )
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
