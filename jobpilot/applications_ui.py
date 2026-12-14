"""Review a single application. The send button is the only transport entry point."""

import streamlit as st

from . import applications, core, gmail, handoff, resumes


def setup(db):
    row = db.execute("select owner from mailbox").fetchone()
    ready = bool(row and gmail.token_path("applications").is_file())
    if ready:
        st.text("Gmail authorization saved for " + row[0])
        if st.button("Check Gmail connection"):
            try:
                creds = gmail.load("applications")
                owner = gmail.check_owner(db, creds, "applications")
            except Exception:  # noqa: BLE001 - keep provider errors private
                st.warning(
                    "Could not verify Gmail. Check your network and retry. If this continues, reconnect below."
                )
            else:
                if (
                    resumes.PROFILE.is_file()
                    and owner != resumes.load().email.casefold()
                ):
                    st.warning(
                        "The Google account differs from the address on your resume."
                    )
                else:
                    st.success(
                        "Gmail connected. Account verified and send permission saved. No email was sent."
                    )
        else:
            st.caption(
                "Access is checked again before sending. Reconnect only if needed."
            )
    else:
        st.info("Sending is off. No Gmail application authorization is saved.")
    label = "Reconnect Gmail for applications" if ready else "Gmail for applications"
    with st.expander(label, expanded=not ready):
        st.caption(
            "Enable the Gmail API and use the Google account shown on your resume. This permission is separate from reply alerts."
        )
        st.link_button(
            "Open Google Auth clients", "https://console.cloud.google.com/auth/clients"
        )
        st.code("private/client-applications.json", language=None)
        if (gmail.PRIVATE / "client-applications.json").is_file():
            try:
                _, port = gmail.oauth_client("applications")
            except (TypeError, ValueError, OSError):
                st.error(
                    "Cannot read the Google OAuth client. Download the original Desktop or Web application JSON from Google Auth clients."
                )
                return bool(ready and row)
            if port:
                st.info(
                    "Web application detected. Open this client in Google Auth clients. "
                    "Under Authorized redirect URIs, add the exact address below, including the final slash, and save. "
                    "Keep your existing JSON file. If the app is in testing, add your Gmail address under Audience → Test users."
                )
                st.code(gmail.WEB_REDIRECT, language=None)
            st.caption(
                "On Google's consent screen, select ‘Send email on your behalf’. Return here to confirm the connection."
            )
            if st.button(
                "Sign in again" if ready else "Connect Gmail for applications"
            ):
                try:
                    gmail.authorize(db, "applications")
                except gmail.ConsentError as exc:
                    st.error(str(exc))
                except TimeoutError:
                    st.error(
                        "Sign-in timed out. Check the Google sign-in tab and try again."
                    )
                except Exception as exc:  # noqa: BLE001 - never display provider error contents
                    st.error(
                        f"Gmail connection failed ({type(exc).__name__}). Close older sign-in tabs and reconnect."
                    )
                else:
                    st.rerun()
        else:
            st.caption(
                "Save the downloaded Desktop client JSON at that path. Refresh to connect. Never paste client secrets or tokens here."
            )
        st.caption(
            "A Gmail message ID confirms acceptance by Gmail. It does not confirm employer review."
        )
    return bool(ready and row)


def go_review(i):
    st.session_state.page = "Listings"
    st.session_state.listing_choice = i


def panel(db, job_id, profile, keys):
    st.subheader("Apply by email")
    job = core.jobs(db)[job_id]
    last = handoff.latest(db, job_id)
    if core.submitted(db, job_id):
        st.info("This application is already recorded.")
        return
    if last and last["phase"] in ("approved", "started", "uncertain"):
        st.warning(
            "Resolve the existing attempt in Application before starting another."
        )
        return
    if (
        job.mode
        and job.mode.casefold() != "remote"
        or job.paid == "no"
        or job.part_time == "no"
        or job.remote_allowed == "no"
    ):
        st.info("Outside your paid, part-time, remote India criteria.")
        return
    match = core.evaluate(job, core.profile(db), [], core.now())
    missing = list(match["unknown"])
    for name in ("paid", "part_time", "remote_allowed"):
        if not getattr(job, name) and name not in missing:
            missing.append(name)
    if missing or match["failed"]:
        if missing:
            st.warning("Verify before sending · " + ", ".join(missing))
        if match["failed"]:
            st.error("Unmet requirements · " + ", ".join(match["failed"]))
        st.button("Review eligibility in Listings", on_click=go_review, args=(job_id,))
    st.caption(
        "Only use a verified employer instruction that explicitly accepts applications by email. Leave portal-only jobs on the manual path."
    )
    if job.url:
        st.link_button("Check employer instructions", job.url)
    elif job.listing_url:
        st.link_button(
            "Review lead and find the employer's own instructions", job.listing_url
        )
    prefix = f"email-{job_id}-"
    suggested, quote = applications.suggested_route(job)
    if suggested:
        st.warning(
            "Suggested address from the public listing. Verify it on the employer’s site."
        )
    recipient = st.text_input(
        "Application email from the employer", value=suggested, key=prefix + "to"
    )
    instructions = st.text_area(
        "Employer instruction including the application address · kept local",
        value=quote,
        key=prefix + "instructions",
    )
    subject = st.text_input(
        "Subject",
        value=f"Application for {job.title}"
        + (f" ({job.requisition})" if job.requisition else ""),
        key=prefix + "subject",
    )
    project = profile.projects[keys[0]]
    default = (
        f"Dear {job.company} hiring team,\n\nI’m applying for the {job.title} position. I’m pursuing a {profile.degree.split('  |')[0]} at {profile.school}.\n\n"
        f"One relevant project is {project.title}. {project.bullets[0]}\n\n"
        f"I’ve attached my resume and would welcome the opportunity to discuss my work.\n{profile.github}\n\nThank you,\n{profile.name}"
    )
    body = st.text_area(
        "Message including required answers",
        default,
        height=270,
        key=prefix + "body-" + keys[0],
    )
    if not recipient or not instructions:
        return
    email = applications.preview(
        db, job_id, keys, recipient, instructions, subject, body
    )
    with st.container(border=True):
        st.text(
            f"{job.company} / {job.title}\nOfficial source · {job.url}\nFrom · {email.sender}\nTo · {email.recipient}\nSubject · {email.subject}\n\n{email.body}"
        )
        st.download_button(
            "Review exact attachment · Resume.pdf",
            email.attachment,
            "Resume.pdf",
            "application/pdf",
            key=prefix + "preview",
        )
        st.caption("SHA-256 · " + email.file_hash)
    if missing or match["failed"]:
        return
    try:
        applications.validate(db, email)
    except ValueError as e:
        st.warning(str(e))
        return
    if not gmail.token_path("applications").is_file():
        st.info("Connect Gmail for applications before sending.")
        return
    verified = st.checkbox(
        "I verified the employer’s instructions, paid remote arrangement, exact hours and dates, all answers and this PDF.",
        key="checked-" + email.digest,
    )
    if st.button(
        "Approve and send this email once",
        type="primary",
        disabled=not verified,
        key="send-" + email.digest,
    ):
        if not verified:
            return
        ref = applications.send_once(db, email, email.digest)
        if ref:
            st.success("Gmail accepted this application. Message ID · " + ref)
        else:
            st.warning(
                "Delivery unclear. Check Gmail Sent and reconcile under Application. No retry will run."
            )
