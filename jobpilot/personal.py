"""Bundle pre-rendered resume variants only into an ignored, owner-only installer."""

import argparse
import base64
import html
import json
import re
from contextlib import closing
from itertools import permutations

from . import core, resumes


def build(db, profile, source):
    if not re.fullmatch(r"[\w-]{25,100}", source):
        raise ValueError("Expected the search spreadsheet ID")
    projects = {
        k: {"title": p.title, "tags": p.tags, "bullet": p.bullets[0]}
        for k, p in profile.projects.items()
        if p.verified and p.bullets
    }
    if not 1 <= len(projects) <= 8:
        raise ValueError("Select one to eight reviewed projects")
    variants = {}
    sample = core.Job(company="Example", title="Internship")

    def render(keys, job):
        try:
            pdf = resumes.pdf(list(resumes.rows(profile, job, keys)))
        except ValueError:
            return None
        return base64.b64encode(pdf).decode("ascii")

    for n in range(1, 4):
        for keys in permutations(projects, n):
            value = render(list(keys), sample)
            if value:
                variants["|".join(keys)] = value
    if not variants:
        raise ValueError("No verified project fits")
    curated = {}
    previous = []
    for i, job in core.jobs(db).items():
        identifier = resumes.identifier(job)
        if identifier in profile.selections:
            keys = resumes.selection(profile, job)
            if keys and all(k in projects for k in keys):
                value = render(keys, job)
                if value:
                    variants[identifier] = value
                    curated[identifier] = keys
        if (
            core.submitted(db, i)
            or db.execute(
                "select 1 from handoffs where job=? and phase in ('started','uncertain','submitted','approved')",
                (i,),
            ).fetchone()
        ):
            previous.append(
                [identifier, job.company, job.title, job.url or job.listing_url]
            )
    return {
        "owner": profile.email.lower(),
        "source": source,
        "projects": projects,
        "variants": variants,
        "curated": curated,
        "previous": previous,
        "name": profile.name,
        "github": profile.github,
        "degree": profile.degree,
        "school": profile.school,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source")
    args = parser.parse_args()
    with closing(core.connect()) as db:
        data = build(db, resumes.load(), args.source)
    code = (core.ROOT / "sheets" / "Personal.gs").read_text(encoding="utf8")
    path = core.ROOT / "private" / "JobPilot-Personal.gs"
    path.write_text(
        code + "\nconst PERSONAL = " + json.dumps(data, ensure_ascii=True) + ";\n",
        encoding="utf8",
    )
    template = (core.ROOT / "sheets" / "setup.html").read_text(encoding="utf8")
    path.with_name("Personal-Setup.html").write_text(
        template.replace("OWNER_ADDRESS", html.escape(data["owner"])).replace(
            "PRIVATE_SCRIPT", html.escape(path.read_text(encoding="utf8"), quote=False)
        ),
        encoding="utf8",
    )
    print("Prepared private installer with", len(data["variants"]), "resume variants.")


if __name__ == "__main__":
    main()
