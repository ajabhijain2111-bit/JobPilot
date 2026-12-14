"""Streamlit controls for a single application. No external actions."""

import streamlit as st

from . import core, handoff


def show(packet):
    j = packet.kit["job"]
    st.text(
        f"{j['company']} / {j['title']}\nRequisition · {j['requisition'] or 'Unavailable'}\nDestination · {packet.kit['link']}"
    )
    st.text(packet.kit["text"])
    st.text("Portal answers")
    for question, answer in packet.answers:
        st.text(f"{question}\n{answer}")
    if not packet.answers:
        st.caption("No additional answers")
    st.text("Attachments")
    for f in packet.files:
        st.text(f"{f.name} · {f.size} bytes\nSHA-256 {f.sha256}")
    if not packet.files:
        st.caption("No attachments")


def review(db, sample, i, kit, previous):
    st.subheader("Review before manual submission")
    st.caption(
        "Check every required question on the portal. Leave the count at zero only when there are no additional answers. Never enter passwords or payment details."
    )
    prefix = f"packet-{sample}-{i}"
    count = st.number_input(
        "Number of portal questions", min_value=0, max_value=100, key=prefix + "count"
    )
    answers = []
    for n in range(count):
        q = st.text_input(f"Question {n + 1}", key=f"{prefix}-q{n}")
        a = st.text_area(f"Answer {n + 1}", key=f"{prefix}-a{n}")
        answers.append((q, a))
    uploads = st.file_uploader(
        "Files you plan to attach manually · up to 10 MB each",
        type=["pdf", "docx"],
        accept_multiple_files=True,
        key=prefix + "files",
    )
    if sample:
        st.caption("Use synthetic data only in Demo.")
    approved = previous and previous["phase"] == "approved"
    try:
        files = [handoff.attachment(f.name, f.getvalue()) for f in uploads]
        packet = handoff.Packet(job=i, kit=kit, answers=answers, files=files)
        packet.check()
    except ValueError:
        if approved:
            handoff.invalidate(db, i, previous["id"])
        st.warning(
            "Complete all answers and check file names and sizes. Any earlier approval has been cleared."
        )
        return
    if approved and previous["digest"] != packet.digest:
        handoff.invalidate(db, i, previous["id"])
        approved = False
        st.warning("The application changed. Review and approve it again.")
    with st.container(border=True):
        show(packet)
        if approved:
            st.success("Approved for one manual handoff. JobPilot sends nothing.")
            if st.button("Start manual handoff", key=f"begin-{previous['id']}"):
                handoff.begin(db, packet, previous["id"])
                st.session_state.active_packet = (previous["id"], packet)
                st.rerun()
            if st.button("Withdraw approval"):
                handoff.invalidate(db, i, previous["id"])
                st.rerun()
        else:
            confirmed = st.checkbox(
                "I verified the destination, draft, all required answers and attachments. Nothing is unresolved.",
                key="confirm-" + packet.digest,
            )
            if st.button(
                "Approve this exact application",
                disabled=not confirmed,
                key="approve-" + packet.digest,
            ):
                handoff.approve(db, packet, confirmed=confirmed)
                st.rerun()


def resolve(db, sample, i, attempt):
    number = attempt["id"]
    email = db.execute(
        "select recipient from email_applications where attempt=?", (number,)
    ).fetchone()
    st.subheader(f"Application attempt #{number}")
    if email:
        st.text("Gmail recipient · " + email[0])
        st.warning(
            "Check Gmail Sent for this exact recipient and resume. Only confirm not sent after verifying that Gmail did not send it."
        )
    active_id, packet = st.session_state.get("active_packet", (None, None))
    try:
        current, _ = core.current_kit(db, i)
    except ValueError:
        current = None
    if (
        attempt["phase"] == "started"
        and active_id == number
        and packet.kit == current
        and packet.digest == attempt["digest"]
    ):
        show(packet)
        st.link_button(
            "Open official portal manually", packet.kit["link"], disabled=sample
        )
        st.info(
            "Submit only once, yourself. If anything differs, stop and reconcile below before preparing another application."
        )
    elif not email:
        st.warning(
            "An earlier handoff may have succeeded. Check the portal or your receipt before continuing. No retry is available while the outcome is unclear."
        )
    with st.form(f"resolve-{sample}-{number}"):
        choice = st.selectbox("Outcome", ["uncertain", "submitted", "not sent"])
        receipt = st.text_input("Portal or receipt reference if submitted")
        attest = st.checkbox("I personally submitted this application")
        checked = st.checkbox(
            "I checked and confirmed this application was not submitted"
        )
        if st.form_submit_button("Record handoff outcome"):
            handoff.reconcile(
                db, i, number, choice, receipt=receipt, attest=attest, checked=checked
            )
            st.session_state.pop("active_packet", None)
            st.rerun()
