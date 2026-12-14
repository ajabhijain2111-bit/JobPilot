"""India internship feeds. No submission, sign-in or candidate data."""

import os
import re
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup
from dotenv import dotenv_values

from . import core
from . import discovery as d

INDIA = re.compile(
    r"\b(?:india|bengaluru|bangalore|hyderabad|secunderabad|chennai|delhi|ncr|noida|gurugram|gurgaon|mumbai|pune|nagpur|kolkata|ahmedabad|kochi|cochin|chandigarh|indore|jaipur|lucknow|mysuru|mysore|thiruvananthapuram|trivandrum|coimbatore|surat|bhubaneswar|vadodara|vizag|goa|karnataka|maharashtra|telangana|kerala|gujarat|tamil nadu|uttar pradesh)\b",
    re.IGNORECASE,
)
TECH = re.compile(
    r"\b(?:ai|ml|sde|sdet|swe|nlp|llm|genai|machine learning|data|analytics|python|backend|back.end|developer|software|speech|computer vision|full.stack|fullstack|research engineer|deep learning)\b",
    re.IGNORECASE,
)
QUERIES = (
    "machine learning intern",
    "python intern",
    "data science intern",
    "software engineer intern",
    "computer vision intern",
)
PROVIDERS = ("greenhouse", "lever", "ashby")


def valid_token(token):
    return bool(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}", token))


def is_india(job):
    return job.role == "internship" and bool(INDIA.search(job.location_label))


def fits_search(job, p):
    text = job.title + " " + job.description
    if core.tags(p.modes) == {"remote"} and not remote_lead(job):
        return False
    if p.paid_only and (
        job.paid == "no"
        or (
            not job.paid
            and re.search(
                r"\b(?:unpaid|un-paid|no stipend|without (?:pay|stipend)|unremunerated)\b",
                text,
                re.IGNORECASE,
            )
        )
    ):
        return False
    return not (
        p.part_time_only
        and (
            job.part_time == "no"
            or not job.part_time
            and re.search(r"\bfull[ -]?time\b", text, re.IGNORECASE)
            and not re.search(r"\bpart[ -]?time\b", text, re.IGNORECASE)
        )
    )


def remote_lead(job):
    """A discovery hint only. Never use a keyword as proof of eligibility."""
    if job.remote_allowed == "no" or job.mode and job.mode.casefold() != "remote":
        return False
    text = f"{job.title} {job.location_label} {job.description}"
    if re.search(
        r"\b(?:not remote|no remote|non.remote|hybrid|on.site only|office only|remote sensing)\b",
        text,
        re.IGNORECASE,
    ):
        return False
    return job.mode.casefold() == "remote" or bool(
        re.search(r"\b(?:remote(?:ly)?|work.from.home|wfh)\b", text, re.IGNORECASE)
    )


def board_jobs(provider, token, company):
    if not valid_token(token) or provider not in PROVIDERS:
        raise ValueError("Invalid board.")
    if provider == "greenhouse":
        return [j for j in d.greenhouse(token, company).jobs if is_india(j)]
    lever = provider == "lever"
    url = d.LEVER + token + "?mode=json" if lever else d.ASHBY + token
    rows = d.Feed.model_validate(d.read(url)).jobs
    results = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if not lever and row.get("isListed") is not True:
            continue
        cat = row.get("categories") if lever else {}
        if not isinstance(cat, dict):
            continue
        country = row.get("country") if lever else None
        if country and str(country).casefold() not in {"in", "india"}:
            continue
        title = row.get("text" if lever else "title")
        kind = cat.get("commitment") if lever else row.get("employmentType")
        if not isinstance(title, str) or not d.INTERNSHIP.search(
            title + " " + str(kind or "")
        ):
            continue
        label = cat.get("location") if lever else row.get("location")
        if not isinstance(label, str):
            continue
        if country and not INDIA.search(label):
            label += " · India"
        link = row.get("hostedUrl" if lever else "jobUrl")
        if not isinstance(link, str) or not link:
            continue
        try:
            posting = row.get("id") or urlsplit(link).path.rstrip("/").split("/")[-1]
            if not posting:
                continue
            job = core.Job(
                title=title,
                company=company,
                source=provider + "/" + token,
                posting=str(posting),
                url=link,
                location_label=label,
                role="internship",
                description=row.get("descriptionPlain") or "",
                mode={
                    "remote": "remote",
                    "hybrid": "hybrid",
                    "on-site": "onsite",
                    "onsite": "onsite",
                }.get(str(row.get("workplaceType")).casefold(), ""),
            )
        except ValueError:
            continue
        if is_india(job):
            results.append(job)
    return results


def jooble_key():
    return (
        os.getenv("JOOBLE_IN_API_KEY")
        or dotenv_values(core.ROOT / ".env", interpolate=False).get("JOOBLE_IN_API_KEY")
        or ""
    )


def jooble(db, query):
    key = jooble_key().strip()
    if not re.fullmatch(r"[a-zA-Z0-9_-]{8,200}", key):
        raise ValueError("Invalid key format.")
    day = core.now().date().isoformat()
    with db:
        db.execute("begin immediate")
        db.execute("insert or ignore into jooble_calls(day) values(?)", (day,))
        if not db.execute(
            "update jooble_calls set used=used+1 where day=? and used<90", (day,)
        ).rowcount:
            raise ValueError("Local daily request cap reached.")
    # The provider puts its key in the URL. Never persist or log it, including on error.
    try:
        with requests.Session() as client:
            client.trust_env = False
            with client.post(
                "https://in.jooble.org/api/" + key,
                json={
                    "keywords": query,
                    "location": "India",
                    "page": 1,
                    "ResultOnPage": 30,
                },
                allow_redirects=False,
                timeout=(5, 15),
                stream=True,
            ) as response:
                if response.status_code != 200:
                    raise ValueError()
                payload = bytearray()
                for chunk in response.iter_content(65536):
                    payload.extend(chunk)
                    if len(payload) > d.MAX_BYTES:
                        raise ValueError()
                if key.encode() in payload:
                    raise ValueError()
                rows = d.Feed.model_validate_json(payload).jobs
    except (requests.RequestException, ValueError, TypeError, KeyError, RecursionError):
        raise ValueError(
            "Jooble India unavailable. Check key and quota locally."
        ) from None
    result = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("id") or not row.get("link"):
            continue
        try:
            job = core.Job(
                title=row["title"],
                company=row["company"],
                location_label=row["location"],
                source="jooble/in",
                posting=str(row["id"]),
                listing_url=row["link"],
                role="internship",
                description=BeautifulSoup(
                    str(row.get("snippet") or ""), "html.parser"
                ).get_text(" ", strip=True),
            )
        except (KeyError, ValueError):
            continue
        if is_india(job) and d.INTERNSHIP.search(job.title):
            result.append(job)
    return result
