"""Local MIME classification and durable delivery without storing message bodies."""

import re
from datetime import datetime
from email import policy
from email.parser import BytesParser
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from . import core

IST = ZoneInfo("Asia/Kolkata")
RULES = {
    "recommendation": r"recommended jobs|jobs for you|job alert|job recommendations|jobs you may like",
    "saved": r"you saved|saved job|saved this|finish your application|complete your application",
    "rejection": r"not selected|not moving forward|will not be moving|regret to inform|unsuccessful|other candidates",
    "receipt": r"application received|received your application|thank you for applying|application submitted",
    "assessment": r"assessment|coding (?:challenge|test)|take.home assignment",
    "interview": r"interview invitation|invite you (?:for|to) (?:an )?interview|schedule (?:your |an )?interview|shortlisted",
    "information": r"please (?:provide|share|send|confirm)|request for (?:additional )?information",
}
ACTIVE = {"rejection", "assessment", "information", "interview"}


def visible(raw):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    text = ""
    for fmt in ("html", "plain"):
        part = msg.get_body(preferencelist=(fmt,))
        if not part:
            continue
        text = part.get_content()
        if fmt == "html":
            soup = BeautifulSoup(text, "html.parser")
            for style in soup.find_all("style"):
                for selector, rule in re.findall(
                    r"([^{}]+)\{([^{}]*)\}", style.get_text()
                ):
                    if re.search(
                        r"display\s*:\s*none|visibility\s*:\s*hidden", rule, re.IGNORECASE
                    ):
                        for name in selector.split(","):
                            if re.fullmatch(r"[.#][\w-]+", name.strip()):
                                for hidden in soup.select(name.strip()):
                                    hidden.decompose()
            for el in soup.select(
                'head,style,script,template,blockquote,[hidden],[aria-hidden="true"],.gmail_quote,.yahoo_quoted,.hidden,.preheader'
            ):
                el.decompose()
            for el in soup.find_all(style=True):
                if el.attrs and re.search(
                    r"display:none|visibility:hidden|opacity:0(?:;|$)|font-size:0|mso-hide:all|max-height:0",
                    re.sub(r"\s", "", el["style"].lower()),
                ):
                    el.decompose()
            for a in soup.find_all("a", href=True):
                if a.get_text(strip=True) and a["href"].startswith("https://"):
                    a.append(" " + a["href"])
            text = soup.get_text(" ", strip=True)
        if text.strip():
            break
    body = re.split(
        r"(?im)(?:^|\s)(?:On [^\n]{1,180} wrote:|From:\s|-----Original Message-----|^>.*)",
        text,
    )[0]
    return str(msg.get("Subject", "")) + "\n" + body


def deadline(text):
    hits = re.findall(
        r"\b(?:deadline|due|complete by|submit by)[: ]+(\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?(?:Z|[+-]\d\d:\d\d))",
        text,
        re.IGNORECASE,
    )
    if len(set(hits)) == 1:
        try:
            return (
                datetime.fromisoformat(hits[0].upper())
                .astimezone(IST)
                .strftime("%Y-%m-%d %H:%M IST")
            )
        except ValueError:
            pass
    return ""


def tracked(db):
    ids = {
        r[0] for r in db.execute("select job from applications where status!='closed'")
    }
    return {k: v for k, v in core.jobs(db).items() if k in ids}


def match(db, text, thread):
    roles = tracked(db)
    hits = {
        r[0]
        for r in db.execute("select job from trusted where thread=?", (thread,))
        if r[0] in roles
    }

    def contains(value):
        return bool(
            value
            and re.search(
                r"(?<!\w)" + re.escape(value) + r"(?!\w)", text, re.IGNORECASE
            )
        )

    links = set()
    for url in re.findall(r'https://[^\s<>"]+', text):
        try:
            links.add(core.canonical(url.rstrip(".,)")))
        except ValueError:
            pass
    for i, j in roles.items():
        if core.canonical(j.url) in links or (
            contains(j.company) and (contains(j.title) or contains(j.requisition))
        ):
            hits.add(i)
    return next(iter(hits)) if len(hits) == 1 else None


def link(mid):
    return "https://mail.google.com/mail/u/0/#all/" + mid


def record(db, mid, i, category, due):
    role = tracked(db)[i]
    body = f"{category.title()} · {role.company} · {role.title}\n{link(mid)}"
    if due:
        body += "\nDeadline " + due
    stamp = core.now().isoformat()
    db.execute(
        "insert or ignore into outbox(event,body,updated) values(?,?,?)",
        ("mail-" + mid, body, stamp),
    )
    if db.execute(
        "update applications set status='employer replied' where job=? and status='submitted'",
        (i,),
    ).rowcount:
        db.execute(
            "insert into events(job,status,proof,created) values(?,'employer replied',?,?)",
            (i, "Gmail " + mid, stamp),
        )


def ingest(db, mid, thread, raw):
    if not all(re.fullmatch(r"[\w-]{1,128}", v) for v in (mid, thread)):
        raise ValueError("Invalid message identifier")
    with db:
        db.execute("begin immediate")
        old = db.execute("select kind from inbox where id=?", (mid,)).fetchone()
        if old:
            return old[0]
        text = visible(raw)
        category = next(
            (k for k, p in RULES.items() if re.search(p, text, re.IGNORECASE)), "other"
        )
        kind = category
        i = None
        due = ""
        if category in ACTIVE:
            i = match(db, text, thread)
            due = deadline(text)
            if i:
                record(db, mid, i, category, due)
            else:
                kind = "review"
        db.execute(
            "insert into inbox values(?,?,?,?,?,?,?)",
            (mid, thread, kind, category, i, due, core.now().isoformat()),
        )
        return kind


def resolve(db, mid, i=None, trust=False):
    with db:
        db.execute("begin immediate")
        r = db.execute(
            "select * from inbox where id=? and kind='review'", (mid,)
        ).fetchone()
        if not r:
            return
        if i:
            if i not in tracked(db):
                raise ValueError("Choose an active tracked role")
            record(db, mid, i, r["category"], r["deadline"])
            if trust:
                db.execute(
                    "insert or replace into trusted values(?,?)", (r["thread"], i)
                )
        db.execute(
            "update inbox set kind=?,job=? where id=?",
            (r["category"] if i else "dismissed", i, mid),
        )


def pending(db):
    return list(db.execute("select * from outbox where state='pending'"))


def deliver(db, send, digest=False, at=None):
    local = (at or core.now()).astimezone(IST)
    if digest and local.hour < 20:
        return
    with db:
        db.execute("begin immediate")
        db.execute("""insert or ignore into outbox(event,body,updated)
        select 'incident-'||id,message,created from notifications where resolved=0 and message not like 'JobPilot estimates%'""")
        rows = pending(db)
        if not rows:
            return
        if (
            digest
            and not db.execute(
                "insert or ignore into digests values(?)", (local.date().isoformat(),)
            ).rowcount
        ):
            return
        # Claim before sending. A crash leaves the affected messages for reconciliation.
        db.executemany(
            "update outbox set state='uncertain',updated=? where event=?",
            [(local.isoformat(), r["event"]) for r in rows],
        )
    for group in [rows] if digest else [[r] for r in rows]:
        try:
            send("\n\n".join(r["body"] for r in group))
        except (OSError, RuntimeError, ValueError):
            # The durable uncertain state is the error report. Transport errors can contain secrets.
            continue
        with db:
            db.executemany(
                "update outbox set state='sent' where event=?",
                [(r["event"],) for r in group],
            )
