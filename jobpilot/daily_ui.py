"""Private search dashboard. Background checks use an independent SQLite connection."""

from datetime import datetime
from threading import Thread

import streamlit as st

from . import cloud, core, daily, india


def worker(manual):
    conn = core.connect()
    try:
        daily.check(conn, manual)
    finally:
        conn.close()


def launch(manual):
    Thread(target=worker, args=(manual,), daemon=True).start()


def review_listing(job):
    st.session_state.page = "Listings"
    st.session_state.listing_choice = job


def tailor_resume(job):
    st.session_state.page = "Resumes"
    st.session_state.resume_choice = job


def cloud_controls(db):
    st.subheader("AWS search worker")
    try:
        result = cloud.remote("status")
        enabled = result["enabled"]
        controls = st.columns(3)
        if controls[0].button(
            "Stop daily search" if enabled else "Resume daily search", type="primary"
        ):
            result = cloud.remote("stop" if enabled else "resume")
            if result["enabled"] == enabled:
                st.error("AWS did not confirm the change. Check worker status.")
                return
            st.rerun()
        if controls[1].button("Sync results"):
            st.success(f"{cloud.sync(db)} new listings from AWS.")
        controls[2].button("Refresh status")
        if enabled:
            st.info(
                "AWS searches daily even when this PC is off. Stop pauses discovery. AWS storage and scheduled checks can still incur charges."
            )
        else:
            st.warning(
                "AWS search stopped until you resume. Your history is preserved. AWS storage and scheduled checks can still incur charges."
            )
        if result["last"]:
            st.text("Latest AWS run · {day} · {state}".format(**result["last"]))
    except RuntimeError as error:
        st.error(str(error))
        st.button("Retry AWS connection")
    except ValueError:
        st.error(
            "AWS import failed. Review conflicting posting IDs. No local records changed."
        )


def local_controls(db, enabled, running):
    controls = st.columns(3)
    if controls[0].button(
        "Stop daily search" if enabled else "Resume daily search", type="primary"
    ):
        daily.enable(db, not enabled)
        if not enabled:
            launch(False)
        st.rerun()
    if controls[1].button("Check now", disabled=not enabled or running):
        launch(True)
        st.info("Check requested. Refresh in a few seconds.")
    controls[2].button("Refresh results")
    if not enabled:
        st.warning(
            "Stopped until you resume. Your listings and application history are preserved."
        )
    elif running:
        st.info(
            "Checking boards. Stop prevents new searches and discards results from the current request."
        )
    else:
        st.caption("Local search enabled · This PC must be running and signed in.")


def dashboard(db, sample):
    if sample:
        st.info("Daily searches use Private only. Open Matches for synthetic examples.")
        return
    enabled = bool(daily.control(db)["enabled"])
    last = db.execute("select * from searches order by id desc limit 1").fetchone()
    running = bool(last and last["state"] == "running")
    st.subheader("India internships")
    profile = core.profile(db)
    remote_only = core.tags(profile.modes) == {"remote"}
    if remote_only:
        st.info(
            "Remote from India only. These listings mention remote work. Verify permission to work from your location before applying."
        )
    st.caption(
        "Daily at 9 AM IST · Searches never submit applications. Email requires individual approval."
    )
    aws = cloud.MARKER.exists()
    if aws:
        cloud_controls(db)
    else:
        local_controls(db, enabled, running)
    if last and not aws:
        stamp = datetime.fromisoformat(last["started"]).astimezone(daily.IST)
        stats = [
            dict(r)
            for r in db.execute(
                "select board,matches,added,status from search_results where run=?",
                (last["id"],),
            )
        ]
        st.text(
            f"Last check · {stamp:%d %b %Y %H:%M} IST · {last['state']} · {sum(r['added'] for r in stats)} new"
        )
        with st.expander(
            "Board results", expanded=last["state"] in ("partial", "failed")
        ):
            if stats:
                st.table(stats)
    found = list(
        db.execute("""select f.job,f.first_run,f.last_run,j.data,a.status,s.day from found f
       join jobs j on j.id=f.job join searches s on s.id=f.last_run
       left join applications a on a.job=f.job order by f.first_run desc,f.job""")
    )
    tech = st.checkbox("Technical internships only", value=True)
    hide = st.checkbox("Hide submitted, closed and unresolved applications", value=True)
    hits = []
    for r in found:
        j = core.Job.model_validate_json(r["data"])
        if not india.fits_search(j, profile):
            continue
        if tech and not india.TECH.search(j.title):
            continue
        if hide and (
            r["status"] in ("closed", "needs-input") or core.submitted(db, r["job"])
        ):
            continue
        hits.append((r, j))
    st.subheader(f"{len(hits)} results")
    st.caption(
        "New discoveries first. Confirm graduation year, deadline, location and remote eligibility in Listings before applying."
    )
    for r, j in hits:
        with st.expander(f"#{r['job']} · {j.company} / {j.title}"):
            if profile.paid_only and j.paid != "yes":
                st.warning("Pay unconfirmed · verify stipend before applying.")
            if profile.part_time_only and j.part_time != "yes":
                st.caption("Verify part-time schedule, hours and dates.")
            st.text(
                f"{j.location_label} · {j.source} · Last seen {r['day']} · {r['status'] or 'Review required'}"
            )
            st.text(j.description[:1800])
            st.button(
                "Tailor resume",
                key=f"tailor-{r['job']}",
                on_click=tailor_resume,
                args=(r["job"],),
            )
            if j.listing_url or j.url:
                st.link_button("View source listing", j.listing_url or j.url)
            st.button(
                "Review in Listings",
                key=f"daily-job-{r['job']}",
                on_click=review_listing,
                args=(r["job"],),
            )
    with st.expander("Manage company boards"):
        if aws:
            st.caption("Stop AWS search before updating its boards and filters.")
        for row in db.execute("select * from boards order by provider,company"):
            name = f"{row['provider']}/{row['token']}"
            enabled_board = st.checkbox(
                f"{row['company']} · {name}", bool(row["enabled"]), key="board-" + name
            )
            if enabled_board != bool(row["enabled"]):
                daily.configure(
                    db, row["provider"], row["token"], row["company"], enabled_board
                )
        with st.form("new-daily-board"):
            provider = st.selectbox("Platform", india.PROVIDERS)
            token = st.text_input("Public board identifier")
            company = st.text_input("Company name")
            if st.form_submit_button("Add board"):
                daily.configure(db, provider, token.strip(), company)
                st.rerun()
        if aws and st.button("Update AWS boards and filters"):
            try:
                cloud.remote("configure", cloud.settings(db))
                st.success("AWS settings saved. Resume search when ready.")
            except RuntimeError as error:
                st.error(str(error))
    if aws:
        st.caption(
            "Jooble uses only the search key configured during deployment. Gmail and resume approvals stay on this PC."
        )
        return
    with st.expander("Jooble India · optional"):
        st.text("Key configured locally" if india.jooble_key() else "No key configured")
        st.caption(
            "Set JOOBLE_IN_API_KEY in the local .env file for broader coverage. Never enter it in chat."
        )
        st.link_button("Register with Jooble India", "https://in.jooble.org/api/about")
