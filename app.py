import json
from pathlib import Path
from tempfile import TemporaryDirectory

import streamlit as st

from jobpilot import (
    applications_ui,
    daily_ui,
    discovery,
    handoff,
    handoff_ui,
    mail,
    resumes,
    sheet_csv,
)
from jobpilot import core as c
from jobpilot import polish as ai

st.set_page_config(page_title="JobPilot", layout="wide")
st.sidebar.title("JobPilot")


def reset_widgets():
    for k in list(st.session_state):
        if k not in ("workspace", "page"):
            del st.session_state[k]


sample = (
    st.sidebar.radio(
        "Workspace", ["Private", "Demo"], key="workspace", on_change=reset_widgets
    )
    == "Demo"
)
page = st.sidebar.radio(
    "Navigate",
    [
        "Daily search",
        "Matches",
        "Discover",
        "Profile",
        "Listings",
        "Resumes",
        "Application",
        "Alerts",
        "Budget",
    ],
    key="page",
)
st.sidebar.caption("Local SQLite · Individual approval required")
db = c.connect(sample)
if sample and not db.execute("select 1 from profile").fetchone():
    c.demo(db)
if sample:
    st.info("Synthetic demo · Switch to Private for your own documents and listings.")
else:
    for row in db.execute("select message from notifications where resolved=0"):
        st.warning(row[0])
st.title(page)


def upload(ext, fn):
    f = st.file_uploader("Choose a local file", type=ext, key=f"upload{sample}{ext[0]}")
    if f and st.button("Import file"):
        (c.ROOT / "private").mkdir(exist_ok=True)
        with TemporaryDirectory(dir=c.ROOT / "private") as d:
            p = Path(d) / Path(f.name).name
            if (
                p.suffix.lower().lstrip(".") not in ext
                or p.parent != Path(d)
                or ":" in p.name
            ):
                raise ValueError("Invalid upload name")
            p.write_bytes(f.getvalue())
            st.success(f"Imported · {fn(db, p)}")


def profile():
    p = c.profile(db)
    with (
        st.expander("Eligibility and ranking preferences", expanded=not p.year),
        st.form(f"preferences-{sample}"),
    ):
        year = st.number_input(
            "Graduation year", value=p.year, step=1, min_value=1900, max_value=2200
        )
        loc = st.text_input("Accepted locations · separate with |", p.locations)
        modes = st.text_input("Work modes", p.modes)
        roles = st.text_input("Role types", p.roles)
        cutoff = st.slider("Minimum fit", 0, 100, p.cutoff)
        paid = st.checkbox("Paid only", p.paid_only)
        part_time = st.checkbox("Part-time only", p.part_time_only)
        if st.form_submit_button("Save preferences"):
            c.save(
                db,
                c.Profile(
                    year=year,
                    locations=loc,
                    modes=modes,
                    roles=roles,
                    cutoff=cutoff,
                    paid_only=paid,
                    part_time_only=part_time,
                ),
            )
            st.rerun()
    upload(["pdf", "docx"], c.extract)
    choices = {r["id"]: r for r in db.execute("select * from suggestions")}
    i = st.selectbox(
        "Review an excerpt",
        [0, *choices],
        format_func=lambda k: f"{k} · {choices[k]['source']}" if k else "Manual entry",
    )
    with st.form(f"review-{sample}-{i}", clear_on_submit=True):
        body = st.text_area(
            "Edit one factual statement", choices[i]["body"] if i else ""
        )
        skills = st.text_input("Verified skill tags · separate with |")
        project = st.checkbox("Project evidence")
        if st.form_submit_button("Confirm reviewed evidence"):
            c.confirm(db, body, skills, project, i)
            st.rerun()
    st.subheader("Verified evidence")
    for e in db.execute("select * from evidence"):
        st.text(f"#{e['id']} · {e['source']} · {e['tags']}\n{e['body']}")
        if st.button("Return to review", key=f"undo{e['id']}"):
            with db:
                db.execute(
                    "insert into suggestions(source,body) values(?,?)",
                    (e["source"], e["body"]),
                )
                db.execute("delete from evidence where id=?", (e["id"],))
            st.rerun()


def discover():
    if sample:
        st.info(
            "Public lookups are disabled in Demo. Switch to Private to preview a Greenhouse board or GitHub project."
        )
        return
    boards, projects = st.tabs(["Greenhouse jobs", "GitHub projects"])
    with boards:
        st.caption(
            "Choose a public board you have permission to use. Only its board token goes to Greenhouse. Filters run locally."
        )
        with st.form("board"):
            token = st.text_input(
                "Greenhouse board token",
                help="The company identifier in job-boards.greenhouse.io/company",
            )
            company = st.text_input("Company name for your records")
            if st.form_submit_button("Preview board"):
                st.session_state.pop("feed", None)
                st.session_state.feed = discovery.greenhouse(token, company)
        feed = st.session_state.get("feed")
        if feed:
            st.caption(
                f"Retrieved {feed.fetched} · {len(feed.jobs)} listings · {feed.skipped} skipped"
            )
            interns = st.checkbox("Internship titles only", True)
            region = st.checkbox("India or remote location hints", True)
            keyword = st.text_input("Search titles and descriptions")
            results = discovery.shortlist(
                feed, interns=interns, region=region, keyword=keyword
            )
            if results:
                st.caption(
                    f"{len(results)} matches · Location hints do not establish eligibility."
                )
                j = st.selectbox(
                    "Select a posting",
                    results,
                    format_func=lambda x: (
                        f"{x.company} / {x.title} · {x.location_label} · {x.posting}"
                    ),
                )
                st.text(
                    f"{j.source} · {j.requisition or 'No requisition listed'}\n{j.url}"
                )
                st.text(j.description or "No description")
                if st.button(
                    "Import selected listing", key=f"import-{j.source}-{j.posting}"
                ):
                    st.success(
                        f"Job #{c.add(db, j)} · Review location, requirements and dates in Listings. Existing entries keep their saved details."
                    )
            else:
                st.info(
                    "No matching listings. Try clearing the filters or paste a job in Listings."
                )
    with projects:
        st.caption(
            "Only the named public repository is queried. No GitHub account connection is used."
        )
        with st.form("repository"):
            name = st.text_input("Public owner/repository")
            if st.form_submit_button("Preview GitHub project"):
                st.session_state.pop("project_preview", None)
                st.session_state.project_preview = discovery.github(name)
        repo = st.session_state.get("project_preview")
        if repo:
            st.text(repo.source)
            st.text(repo.description)
            st.text(
                "Repository languages · " + (", ".join(repo.languages) or "Unavailable")
            )
            st.text(repo.excerpt or "README excerpt unavailable")
            st.warning(
                ("Forked repository. " if repo.fork else "")
                + "Repository content cannot establish your individual work, skills or results. Describe only what you can verify."
            )
            with st.form("contribution-" + repo.name, clear_on_submit=True):
                body = st.text_area("What did you personally contribute?")
                if st.form_submit_button("Send to local profile review"):
                    discovery.suggest(db, repo, body)
                    st.success(
                        "Pending review in Profile. Confirm your statement and skill tags there."
                    )


def listings():
    st.caption(
        "To import JobPilot leads from Google Sheets, download the Listings tab as CSV. Review pay, hours, dates and remote eligibility before applying."
    )
    upload(["csv"], sheet_csv.import_listings)
    items = c.jobs(db)
    i = st.selectbox(
        "Paste or review a listing",
        [0, *items],
        key="listing_choice",
        format_func=lambda k: f"{k} · {items[k].title}" if k else "New listing",
    )
    old = items[i].model_dump(mode="json") if i else {}
    if old.get("listing_url"):
        st.link_button(
            "Review source listing · verify employer URL separately",
            old["listing_url"],
            disabled=sample,
        )
    if old.get("location_label"):
        st.text("Original location · " + old["location_label"])
        st.caption(
            "Verify the applicable location before entering it below. Check remote permission separately."
        )
    st.caption(
        "Leave unknown fields blank. Use | between skills or accepted graduation years. For remote roles enter an explicitly permitted location."
    )
    labels = {
        "availability": "Start date works for me",
        "paid": "Paid internship confirmed",
        "part_time": "Part-time arrangement confirmed",
        "hours": "Weekly hours work for me",
        "duration": "Duration works for me",
        "remote_allowed": "Remote work allowed from my location",
        "authorization": "Work authorization confirmed",
        "must": "All other mandatory conditions met",
        "open": "Confirmed open",
        "years": "Accepted graduation years",
        "deadline": "Deadline with offset · YYYY-MM-DDTHH:MM+05:30",
        "posted": "Posted · YYYY-MM-DD",
        "role": "Role type · internship or full-time",
        "mode": "Mode · remote, onsite or hybrid",
        "url": "Official HTTPS apply link",
    }
    with st.form(f"listing-{sample}-{i}"):
        values = {}
        cols = st.columns(2)
        for n, k in enumerate(c.Job.model_fields):
            if k in ("location_label", "listing_url"):
                if old.get(k):
                    values[k] = old[k]
                continue
            label = labels.get(k, k.title())
            v = old.get(k) or ""
            col = cols[n % 2]
            if k in (
                "availability",
                "paid",
                "part_time",
                "hours",
                "duration",
                "remote_allowed",
                "authorization",
                "must",
                "open",
            ):
                opts = ["", "yes", "no"]
                value = col.selectbox(label, opts, index=opts.index(v))
            elif k == "description":
                value = col.text_area("Paste listing description", v)
            else:
                value = col.text_input(
                    label,
                    v,
                    disabled=bool(
                        i
                        and (
                            k in ("posting", "source", "company")
                            or (k == "requisition" and old.get("requisition"))
                            or (k == "url" and old.get("url"))
                        )
                    ),
                )
            if value:
                values[k] = value
        if st.form_submit_button("Save listing"):
            j = c.Job(**values)
            if i:
                with db:
                    db.execute(
                        "update jobs set data=?,url=? where id=?",
                        (j.model_dump_json(), c.canonical(j.url), i),
                    )
                st.success("Review saved")
            else:
                st.success(f"Canonical job #{c.add(db, j)}")
    if i:
        for r in db.execute("select * from sources where job=?", (i,)):
            st.text(r["received"])
            st.json(json.loads(r["original"]), expanded=False)


def matches():
    rows = c.rank(db)
    best = [m for m in rows if m["actionable"]][:3]
    review = [m for m in rows if m["state"] == "needs verification"]
    st.caption(
        "Fit prioritizes your review. Points cover required skills (60), projects (25) and preferred skills (15)."
    )
    tabs = st.tabs([f"Top three · {len(best)}", f"Verify · {len(review)}", "All roles"])
    for tab, group in zip(tabs, [best, review, rows]):
        with tab:
            if not group:
                st.info("No matches here yet. Check Profile and Listings.")
            for m in group:
                with st.container(border=True):
                    st.text(f"#{m['id']}   {m['title']}   /   {m['company']}")
                    st.progress(
                        m["score"],
                        text=f"{m['score']} fit · {m['state']} · {m['status']}",
                    )
                    st.text(
                        f"Points {m['points']}   ·   Matched {', '.join(m['matched']) or 'none'}   ·   Gaps {', '.join(m['gaps']) or 'none'}"
                    )
                    for key in ("failed", "unknown", "duplicates"):
                        if m[key]:
                            st.text(f"{key.title()} · {m[key]}")
                    for eid in m["evidence"]:
                        st.text(
                            f"#{eid}  "
                            + db.execute(
                                "select body from evidence where id=?", (eid,)
                            ).fetchone()[0]
                        )


def resume_page():
    if sample:
        st.info("Resume drafts are available in Private only.")
        return
    applications_ui.setup(db)
    if not resumes.PROFILE.is_file():
        st.info(
            "Set up your reviewed project library in private/resume.json. See README for the local template."
        )
        return
    profile_data = resumes.load()
    items = c.jobs(db)
    if not items:
        st.info("Import a listing to tailor your resume.")
        return
    i = st.selectbox(
        "Choose a job",
        list(items),
        key="resume_choice",
        format_func=lambda k: f"#{k} · {items[k].company} / {items[k].title}",
    )
    job = items[i]
    tailored = resumes.identifier(job) in profile_data.selections
    st.caption(
        "Curated project selection"
        if tailored
        else "Suggested from title and description keywords. Check the full posting before using this draft."
    )
    with st.expander("Listing details"):
        st.text(job.description)
    available = {k: v for k, v in profile_data.projects.items() if v.verified}
    keys = st.multiselect(
        "Projects in resume order · remove and reselect to reorder",
        list(available),
        default=resumes.selection(profile_data, job),
        format_func=lambda k: available[k].title,
        max_selections=3,
        key=f"project-selection-{i}",
    )
    if not keys:
        st.info("Choose up to three relevant projects.")
        return
    for k in keys:
        project = available[k]
        with st.expander(project.title):
            st.text(project.source)
            st.text(
                "Matching keywords · "
                + (
                    ", ".join(resumes.terms(project, job))
                    or "None in the saved listing"
                )
            )
            if project.repo:
                st.link_button("Open project on GitHub", project.repo, key="repo-" + k)
    content = list(resumes.rows(profile_data, job, keys))
    st.subheader("Review draft")
    with st.container(border=True):
        for kind, line, right, _ in content:
            if kind == "section":
                st.subheader(line)
            else:
                st.text(
                    ("• " if kind == "bullet" else "")
                    + line
                    + ("   ·   " + right if right else "")
                )
    st.caption(
        "Review your resume before applying. Use Application for portals or the email section below for employer-approved email applications."
    )
    pdf, docx = resumes.generate(profile_data, job, keys)
    left, right = st.columns(2)
    left.download_button("Download PDF", pdf, f"Resume-{i}.pdf", "application/pdf")
    right.download_button(
        "Download Word",
        docx,
        f"Resume-{i}.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    applications_ui.panel(db, i, profile_data, keys)


def application():
    rows = {r["id"]: r for r in c.rank(db)}
    if not rows:
        return st.info("Import a listing first.")
    i = st.selectbox(
        "Role",
        list(rows),
        format_func=lambda k: f"{k} · {rows[k]['title']} / {rows[k]['company']}",
    )
    m = rows[i]
    st.text(m["state"] + " · " + m["status"])
    previous = handoff.latest(db, i)
    if previous:
        with st.expander("Application attempt history"):
            st.table(
                [
                    dict(r)
                    for r in db.execute(
                        "select id,phase,created,updated,proof from handoffs where job=? order by id desc",
                        (i,),
                    )
                ]
            )
    if previous and previous["phase"] in ("started", "uncertain"):
        handoff_ui.resolve(db, sample, i, previous)
        return
    sent = c.submitted(db, i)
    if sent:
        st.info(
            "Submission or employer reply already recorded. Another handoff is blocked."
        )
    if (
        not sent
        and m["state"] == "eligible"
        and m["status"] != "closed"
        and st.button("Prepare local kit")
    ):
        c.draft(db, i)
        st.rerun()
    row = db.execute(
        "select kit from drafts where job=? order by created desc,id desc limit 1", (i,)
    ).fetchone()
    if row:
        kit = json.loads(row[0])
        st.caption(
            "Last saved kit · Prepare again after changing evidence or requirements."
        )
        st.text(kit["text"])
        st.text(
            "Suggested bullet order · " + str([e["id"] for e in kit["bullet_order"]])
        )
        st.text("Missing answers · " + ", ".join(kit["missing"]))
        current = (
            not sent
            and m["state"] == "eligible"
            and m["status"] not in ("closed", "needs-input")
            and kit == c.draft(db, i, persist=False)
        )
        if not current and previous and previous["phase"] == "approved":
            handoff.invalidate(db, i, previous["id"])
        if current:
            st.link_button(
                "Inspect official listing and portal questions",
                kit["link"],
                disabled=sample,
            )
            handoff_ui.review(db, sample, i, kit, previous)
        elif not sent:
            st.caption(
                "Resolve eligibility and any needs-input status, then prepare a current kit to enable review."
            )
        if not sample and current:
            with st.expander("Optional OpenAI polish"):
                try:
                    payload, cost, key = ai.preview(kit)
                    st.caption(
                        f"Maximum estimate USD {cost / ai.USD:.7f} · Review the entire outgoing request"
                    )
                    st.json(payload)
                    cached = db.execute(
                        "select body from cache where fingerprint=?", (key,)
                    ).fetchone()
                    if cached:
                        st.text(cached[0])
                    elif st.button("Polish this draft with OpenAI", key=key):
                        st.text(ai.polish(db, kit, payload["model"]))
                except ValueError as e:
                    st.info(str(e))
    with st.form(f"status-{sample}-{i}", clear_on_submit=True):
        states = ["employer replied", "closed"] if sent else c.STATES
        state = st.selectbox(
            "Record manual status",
            states,
            index=states.index(m["status"]) if m["status"] in states else 0,
        )
        proof = st.text_input("Portal or receipt reference")
        attest = st.checkbox("I personally submitted this application")
        if st.form_submit_button("Record event"):
            c.status(db, i, state, proof, attest)
            st.rerun()
    st.table(
        [
            dict(r)
            for r in db.execute(
                "select created,status,proof from events where job=? order by id desc",
                (i,),
            )
        ]
    )


def alerts():
    if sample:
        st.info("Gmail is off in Demo. Try a synthetic assessment here.")
        if st.button("Simulate assessment"):
            mail.ingest(
                db,
                "sample1",
                "example",
                b"Subject: Vision ML intern assessment\r\n\r\nSample 1",
            )
    else:
        st.caption(
            "Use the Gmail CLI to check for updates. Refresh this page to see new results."
        )
        st.button("Refresh alerts")
    roles = mail.tracked(db)
    st.subheader("Needs review")
    reviews = list(db.execute("select * from inbox where kind='review'"))
    if not reviews:
        st.caption("No messages awaiting a decision.")
    for r in reviews:
        mid = r["id"]
        st.link_button(
            "Review " + r["category"] + " in Gmail", mail.link(mid), disabled=sample
        )
        with st.form("match" + mid):
            job = st.selectbox(
                "Assign to role",
                [None, *roles],
                format_func=lambda i: (
                    f"#{i} · {roles[i].company} / {roles[i].title}" if i else "Dismiss"
                ),
            )
            trust = st.checkbox("Trust this thread for future replies")
            if st.form_submit_button("Save decision"):
                mail.resolve(db, mid, job, trust)
                st.rerun()
    st.subheader("Updates")
    for r in db.execute("select * from outbox order by rowid desc"):
        with st.container(border=True):
            st.text(r["body"])
            st.caption("Email delivery · " + r["state"])
            event = r["event"]
            if r["state"] == "uncertain":
                st.warning("Check Sent before recording a delivery outcome.")
                for label, state in [
                    ("Confirmed sent", "sent"),
                    ("Confirmed unsent · allow retry", "pending"),
                ]:
                    if st.button(label, key=state + event):
                        with db:
                            db.execute(
                                "update outbox set state=? where event=? and state='uncertain'",
                                (state, event),
                            )
                        st.rerun()


def budget():
    if sample:
        return st.info("Polish is disabled in the demo.")
    limits = db.execute("select * from limits").fetchone()
    st.metric(
        "JobPilot only · estimated USD including pending",
        f"{ai.spent(db) / ai.USD:.7f}",
    )
    st.caption(
        "Account balance unknown. One attempt per Kolkata day. Pending charges remain reserved."
    )
    st.table(
        [
            dict(r)
            for r in db.execute("select day,state,cost/10000000.0 as USD from ledger")
        ]
    )
    cap = st.number_input(
        "Lifetime budget in USD", min_value=0.0, value=limits["cap"] / ai.USD, step=0.01
    )
    if st.button("Confirm lifetime budget change"):
        with db:
            db.execute("update limits set cap=?", (round(cap * ai.USD),))
        st.rerun()
    if limits["paused"] and st.button("Re-enable paid mode"):
        ai.resume(db)
        st.rerun()


try:
    {
        "Daily search": lambda: daily_ui.dashboard(db, sample),
        "Matches": matches,
        "Discover": discover,
        "Profile": profile,
        "Listings": listings,
        "Resumes": resume_page,
        "Application": application,
        "Alerts": alerts,
        "Budget": budget,
    }[page]()
except (ValueError, OSError) as e:
    st.error(
        "Check required fields, dates, file format and HTTPS link."
        if hasattr(e, "errors")
        else str(e)
    )
finally:
    db.close()
