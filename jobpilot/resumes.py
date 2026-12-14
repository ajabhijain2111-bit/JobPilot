"""Local resume drafts. Job text selects existing statements and never supplies claims."""

import re
from io import BytesIO

from docx import Document
from docx.enum.text import WD_TAB_ALIGNMENT
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from pydantic import BaseModel, ConfigDict, Field, field_validator
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from . import core

PROFILE = core.ROOT / "private" / "resume.json"


class Project(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str
    tools: str
    repo: str = ""
    source: str
    bullets: list[str] = Field(min_length=1)
    tags: list[str] = Field(min_length=1)
    verified: bool = False

    @field_validator("repo")
    @classmethod
    def github_only(cls, value):
        if value and not re.fullmatch(r"https://github\.com/[\w-]+/[\w.-]+", value):
            raise ValueError("Expected a GitHub repository URL")
        return value


class Profile(BaseModel):
    name: str
    phone: str
    email: str
    github: str = Field(pattern=r"^https://github\.com/[A-Za-z0-9-]+$")
    school: str
    degree: str
    years: str
    employer: str
    dates: str
    experience: list[str]
    skills: dict[str, str]
    activities: str
    projects: dict[str, Project]
    selections: dict[str, list[str]] = {}
    summaries: dict[str, str] = {}


def load(path=PROFILE):
    return Profile.model_validate_json(path.read_text(encoding="utf8"))


def terms(project, job):
    text = f"{job.title} {job.required} {job.preferred} {job.description}"
    return [
        t
        for t in project.tags
        if re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", text, re.IGNORECASE)
    ]


def identifier(job):
    return f"{job.source}/{job.posting}"


def selection(profile, job):
    available = {k: v for k, v in profile.projects.items() if v.verified}
    curated = profile.selections.get(identifier(job))
    if curated:
        return [k for k in curated if k in available][:3]

    def score(key):
        matches = terms(available[key], job)
        return sum(4 if t.casefold() in job.title.casefold() else 1 for t in matches)

    return [k for k in sorted(available, key=score, reverse=True) if score(k)][:3]


def rows(profile, job, keys):
    if not 1 <= len(keys) <= 3 or len(set(keys)) != len(keys):
        raise ValueError("Choose one to three distinct projects.")
    projects = [profile.projects[k] for k in keys]
    if not all(p.verified for p in projects):
        raise ValueError("Unverified project")
    yield "name", profile.name, "", ""
    yield (
        "contact",
        f"{profile.phone}   |   {profile.email}   |   {profile.github.removeprefix('https://')}",
        "",
        profile.github,
    )
    if (
        keys == profile.selections.get(identifier(job))
        and identifier(job) in profile.summaries
    ):
        yield "summary", profile.summaries[identifier(job)], "", ""
    yield "section", "Education", "", ""
    yield "title", profile.school, profile.years, ""
    yield "body", profile.degree, "", ""
    yield "section", "Experience", "", ""
    yield "title", profile.employer, profile.dates, ""
    for line in profile.experience:
        yield "bullet", line, "", ""
    yield "section", "Selected projects", "", ""
    for p in projects:
        yield "title", p.title, p.tools, p.repo
        for line in p.bullets:
            yield "bullet", line, "", ""
    yield "section", "Technical skills", "", ""
    for label, value in profile.skills.items():
        yield "body", label + "  |  " + value, "", ""
    yield "section", "Campus involvement", "", ""
    yield "body", profile.activities, "", ""


# size, extra space above, bold, text colour
STYLES = {
    "name": (24, 0, True, "16283D"),
    "contact": (10, 3, False, "176278"),
    "summary": (10.7, 8, False, "273950"),
    "section": (10.4, 11, True, "126078"),
    "title": (11, 5, True, "182F46"),
    "body": (10.3, 2, False, "223447"),
    "bullet": (10.4, 2, False, "223447"),
}
W, H = A4
MARGIN = 41


def layout(content, scale):
    result = []
    height = 0
    for kind, text, right, url in content:
        size, gap, bold, color = STYLES[kind]
        size *= scale
        font = "Helvetica-Bold" if bold else "Helvetica"
        width = W - 2 * MARGIN - (13 if kind == "bullet" else 0)
        if right:
            width -= stringWidth(right, "Helvetica", 9.4 * scale) + 12
        lines = simpleSplit(
            text.upper() if kind == "section" else text, font, size, width
        )
        if width <= 0 or any(
            stringWidth(line, font, size) > width + 0.2 for line in lines
        ):
            raise ValueError("Shorten a long title, contact line or skill.")
        height += gap * scale
        for index, line in enumerate(lines):
            height += size * 1.26
            result.append(
                (
                    kind,
                    line,
                    right if index == 0 else "",
                    url,
                    font,
                    size,
                    color,
                    index,
                    height,
                )
            )
        if kind == "section":
            height += 4
    return result, height


def pdf(content):
    for scale in (1.05, 1.02, 1, 0.97, 0.94, 0.91):
        lines, height = layout(content, scale)
        if height <= H - 2 * MARGIN:
            break
    else:
        raise ValueError("Select fewer projects to fit a single page.")
    stream = BytesIO()
    page = Canvas(stream, pagesize=A4, invariant=1)
    page.setTitle(content[0][1] + " | Resume")
    page.setAuthor(content[0][1])
    extra = min(1.2, (H - 2 * MARGIN - height) / max(len(lines), 1))
    for n, (kind, line, right, url, font, size, color, index, used) in enumerate(lines):
        y = H - MARGIN - used - n * extra
        x = MARGIN
        if kind == "bullet":
            if not index:
                page.setFillColorRGB(0.10, 0.36, 0.45)
                page.circle(x + 3, y + 3.3, 1.45, fill=1, stroke=0)
            x += 13
        page.setFillColor("#" + color)
        page.setFont(font, size)
        page.drawString(x, y, line)
        end = x + stringWidth(line, font, size)
        if url:
            start = (
                end - stringWidth(line.split(" | ")[-1].strip(), font, size)
                if kind == "contact"
                else x
            )
            page.linkURL(url, (start, y - 2, end, y + size), relative=0)
            page.setStrokeColor("#7AABB6")
            page.setLineWidth(0.45)
            page.line(start, y - 2, end, y - 2)
        if right:
            page.setFont("Helvetica", 9.4 * scale)
            page.setFillColor("#435C71")
            page.drawRightString(W - MARGIN, y, right)
        if kind == "section":
            page.setStrokeColor("#ADCAD0")
            page.setLineWidth(0.6)
            page.line(end + 9, y + 3, W - MARGIN, y + 3)
    page.save()
    return stream.getvalue()


def word(content):
    doc = Document()
    section = doc.sections[0]
    section.page_width = Pt(W)
    section.page_height = Pt(H)
    section.top_margin = section.bottom_margin = section.left_margin = (
        section.right_margin
    ) = Pt(MARGIN)
    doc.core_properties.author = content[0][1]
    doc.core_properties.title = "Resume"
    for kind, text, right, url in content:
        size, gap, bold, color = STYLES[kind]
        para = doc.add_paragraph()
        fmt = para.paragraph_format
        fmt.space_before = Pt(gap)
        fmt.space_after = Pt(0)
        fmt.line_spacing = Pt(size * 1.24)
        fmt.keep_with_next = kind in ("section", "title")
        if kind == "bullet":
            fmt.left_indent = Pt(13)
            fmt.first_line_indent = Pt(-13)
            text = "•   " + text
        run = para.add_run(text.upper() if kind == "section" else text)
        run.bold = bold
        run.font.name = "Calibri"
        run.font.size = Pt(size)
        run.font.color.rgb = RGBColor.from_string(color)
        if url:
            link = OxmlElement("w:hyperlink")
            link.set(
                qn("r:id"),
                para.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True),
            )
            link.append(run._r)
            para._p.append(link)
            run.underline = True
        if right:
            fmt.tab_stops.add_tab_stop(Pt(W - 2 * MARGIN - 1), WD_TAB_ALIGNMENT.RIGHT)
            side = para.add_run("\t" + right)
            side.font.name = "Calibri"
            side.font.size = Pt(9.5)
            side.font.color.rgb = RGBColor.from_string("435C71")
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def generate(profile, job, keys):
    content = list(rows(profile, job, keys))
    return pdf(content), word(content)
