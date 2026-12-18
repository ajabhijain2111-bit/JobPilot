# JobPilot

JobPilot finds internships, prepares tailored resumes and tracks applications for one owner. Email submissions require individual approval.

- [Google Sheets daily search](sheets/README.md) runs while your PC is off. Use Control B2 to stop or resume.
- [Personal phone approvals](sheets/PERSONAL.md) prepares drafts in a separate private Google account.
- [Optional AWS search](deploy/README.md) requires an explicit deployment and can incur charges.

Choose one daily search scheduler to avoid overlapping searches. The local app needs Python 3.11+ and uv. Run commands from this directory. The first sync downloads dependencies. The demo then runs offline.

## Windows PowerShell

```powershell
uv sync --locked
.\.venv\Scripts\python -m streamlit run app.py
```

## macOS and Linux

```sh
uv sync --locked
.venv/bin/python -m streamlit run app.py
```

Open [JobPilot](http://127.0.0.1:8501) on the same computer. Stop with Ctrl+C. The project config binds Streamlit to loopback and disables usage telemetry. Keep the app local. There is no login.

## Daily India search

The app opens in **Private → Daily search**. On Windows you can double-click **Start JobPilot.cmd** after installation. The dashboard is independent of the scheduled worker. Closing the dashboard leaves the schedule in place. Demo is optional and uses a different database.

For a new installation on Windows with India Standard Time, register the current-user task once in PowerShell, then enable discovery. The second command also checks today's boards if it is past 9 AM IST.

```powershell
.\schedule.ps1
.\.venv\Scripts\python -m jobpilot.daily resume
```

**Stop daily search** stops future checks and discards results of a board request in progress. **Resume daily search** restores the schedule and preserves applications. **Check now** performs a manual refresh. Click **Refresh results** to see progress. The daily task runs at 9 AM IST and catches up at sign-in. Your PC must be on, online and signed in for local searches. A missed day does not create a backlog of applications. To unregister the task run `.\schedule.ps1 -Remove`. For AWS, see [Run searches on AWS Lambda](deploy/README.md).

The seven initial public boards are Enterpret, Hevo Data, Wayground, Merkle Science, Composio, Airbound and Atlys. Use **Manage company boards** to choose more. These [Greenhouse](https://developers.greenhouse.io/job-board.html), [Lever](https://github.com/lever/postings-api) and [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api) searches use public listing endpoints. They cover configured employers only. The location filter looks for India, known Indian locations or an explicit Indian country code. Generic remote roles are excluded. Confirm the actual location and other eligibility details before applying. Turn off the technical title filter to see all imported internships. Last seen dates reflect observations. Missing listings are retained for review.

**Optional broader coverage** uses a free [Jooble India API key](https://in.jooble.org/api/about). Set `JOOBLE_IN_API_KEY` in the ignored local `.env` file using a text editor. Keep the key private. A US key does not work for India. JobPilot queries the first page for five technical internship searches per run. A local ceiling of 90 attempts per UTC day leaves room under [Jooble's free 100 request limit](https://help.jooble.org/en/support/solutions/articles/60001448238-rest-api-documentation). Other apps may use the same allowance. Jooble links are discovery leads. Verify and enter the employer's official apply URL separately.

Schema version 4 stores board settings, run results and job sightings in `private/owner.sqlite`. Keep this file across restarts. Searches never submit applications or contact recruiters. Repeated posting IDs, canonical links and matching company requisitions reuse records. Potential duplicate applications across sites are blocked for review when a similar job is already submitted or unresolved. Record external submissions in Application so the tracker knows about them. The pause control covers job discovery only. Gmail has its own optional worker.

## Send one approved application by Gmail

Use **Private → Resumes → Gmail for applications**. The scheduled search never sends resumes. No AWS account or OpenAI API key is needed for delivery. Use the same Gmail address as the one on the resume.

1. Create or select a Google Cloud project and [enable the Gmail API](https://console.cloud.google.com/apis/library/gmail.googleapis.com). Configure Google Auth Platform branding and audience. If the app is external and in Testing, add your Gmail address as a test user.
2. In [Google Auth Platform → Clients](https://console.cloud.google.com/auth/clients), create a **Desktop app** OAuth client as described in the [Gmail Python quickstart](https://developers.google.com/workspace/gmail/api/quickstart/python). If using an existing **Web application** client, add `http://127.0.0.1:8765/` under Authorized redirect URIs and save. Include the trailing slash. Download the JSON and save it at `private/client-applications.json`. Keep credentials and tokens local. Never paste them into chat.
3. Refresh the dashboard and choose **Connect Gmail for applications**. Complete Google consent in your browser. The CLI equivalent is `uv run --locked python -m jobpilot.gmail authorize-applications`. This connection uses [gmail.send](https://developers.google.com/workspace/gmail/api/auth/scopes) and identity verification. It does not read the inbox. Gmail alerts and employer applications have separate local authorizations.
4. Confirm the employer explicitly accepts email for this vacancy. Verify the employer's own HTTPS posting, location, accepted graduation year, deadline and timezone, pay, part-time arrangement, authorization, dates, hours, duration and must-haves in **Listings**. Unknown details block sending. An aggregator link or generic contact mailbox is insufficient.
5. Open **Resumes**, choose projects and check the proposed email. Direct employer board instructions may prefill one address. Otherwise enter the exact recipient and copy the employer's application instruction. Include all requested answers and any required subject format. Only one PDF is supported. Use the portal if the employer requires another channel or more files.
6. Inspect **Review exact attachment**, verify the details and click **Approve and send this email once**. This immediately sends the displayed draft using [Gmail's message API](https://developers.google.com/workspace/gmail/api/guides/sending). There is no later background send. Changing the payload requires a fresh approval.

Schema 5 stores the sender, recipient, fingerprints, status and Gmail message ID locally. Gmail acceptance is not proof of employer receipt. An interrupted or uncertain send blocks repeat attempts. Check Gmail Sent and resolve under **Application**. Never mark an unclear outcome as unsent just to try again.

In **Profile**, select remote mode, paid only and part-time only to focus discovery. Listings with unclear pay or hours stay visible for review. Search terms are hints. Verify each listing against the employer's instructions.

## Tailor a resume

Use **Daily search → Tailor resume** or open **Resumes** in Private. Select a role, review the suggested project order, inspect the project sources and download the PDF or editable Word draft. To reorder projects, remove and reselect them. You can then review the exact attachment in Application. Nothing is submitted.

The local project library lives in `private/resume.json`. A new checkout can use [the fictional template](fixtures/resume.example.json) as a starting point. Replace every example field before use. This file is separate from the SQLite evidence used in application letters. Only mark a project verified after checking your own contribution, tools and measurements. Each project can reference a public GitHub repository. GitHub links in an exported PDF are clickable.

The selector gives more weight to title keywords than description keywords. It uses at most three verified projects. Optional `selections` and `summaries` use a key made from the listing source, a slash and its posting ID. A custom summary appears only with its matching project selection. Listing text is never inserted into the resume. All formatting and selection run locally. Review the Word layout in your editor before printing.

## Walkthrough

1. **Demo** loads a fictional 2030 graduate, ten listings and three kits in `private/sample.sqlite`. The first three matches score 100, 93 and 85. Their synthetic deadlines are in June 2030. The demo respects actual deadlines and saved status on subsequent runs.
2. **Private** uses `private/owner.sqlite`. In Profile set graduation year and accepted locations, modes, role types and cutoff. Confirm only facts you can support. Upload a text PDF or DOCX under 10 MB, edit one excerpt at a time and tag it. You can enter facts manually for scanned pages. No OCR. Return an incorrect fact to review and regenerate affected kits. Historical snapshots remain stored.
3. **Listings** accepts pasted text with manually entered criteria or a UTF-8 CSV matching [the fixture](fixtures/jobs.csv). Title and company identify the listing. Leave unknown values empty. Enter accepted years, locations and skill tags as exact values separated by `|`. Dates use ISO format. Give deadlines a time and UTC offset. A missing offset needs review. Keep date-only deadlines in the description until verified.
4. Check start date (`availability`), weekly hours, duration, authorization, remote permission, other mandatory criteria (`must`) and open status individually using yes, no or blank. Use a location specific enough to establish feasibility. A country preference alone cannot establish that you can relocate. Verify mandatory skills separately from the scored skill tags. A missing tag indicates a gap in evidence.
5. **Matches** separates explicit failures from unresolved checks. A deadline closes at the specified instant. The top three eligible roles above or at the cutoff get priority. Required skill coverage earns up to 60 points, project evidence for a required skill earns 25, and preferred coverage earns up to 15. An empty preferred list earns zero preferred points. Ties use job ID. Scores measure fit for review and cannot predict interviews.
6. **Application** shows the draft, recommended evidence order, gaps and official link. Verify the destination yourself. HTTPS validation cannot establish employer ownership. Submit portal applications manually. Record saved and submitted separately. Submission requires either a reference or your explicit attestation. Email applications use the separate approval workflow in Resumes.

## CLI

Use `uv run --locked python` in either shell. Without `--demo` these commands operate on private data. The standalone demo command always uses sample data.

```sh
uv run --locked python -m jobpilot --demo rank
uv run --locked python -m jobpilot --demo draft 1
uv run --locked python -m jobpilot --demo status 1 saved
uv run --locked python -m jobpilot --demo status 1 submitted --receipt SAMPLE-123
uv run --locked python -m jobpilot --demo history
uv run --locked python -m jobpilot profile private/resume.pdf
uv run --locked python -m jobpilot review
uv run --locked python -m jobpilot preferences private/preferences.json
uv run --locked python -m jobpilot jobs private/jobs.csv
uv run --locked python -m jobpilot job private/listing.json
uv run --locked python -m jobpilot rank
```

The preferences file contains the inner `profile` object from [profile.json](fixtures/profile.json) with your own settings. A listing JSON object uses the CSV field names. Run `uv run --locked python -m jobpilot confirm --help` for manual verification. Prefer the UI for sensitive data to avoid shell history. CLI results can include reviewed text.

## Optional OpenAI polish

Free local drafts are always available. In Private, open a current kit and inspect the request preview before choosing **Polish this draft with OpenAI**. Set OPENAI_API_KEY locally via environment or ignored .env. Never put keys in the app or source files. JOBPILOT_MODEL selects a priced model. Unknown models are blocked.

[OpenAI standard pricing](https://developers.openai.com/api/docs/pricing) checked 2026-12-14, in USD per million uncached input and output tokens.

| Model | Input | Output | Maximum estimate per attempt |
|---|---:|---:|---:|
| gpt-6-luna (default) | 0.10 | 0.50 | 0.000325 |
| gpt-6.1-terra | 1.00 | 5.00 | 0.003250 |

Estimates assume standard processing without account-specific surcharges. Recheck rates before enabling paid use. The app limits the serialized request to 1,700 UTF-8 bytes and reserves for 2,000 input tokens including framing plus a hard 250 output tokens. Only short reviewed excerpts and requirement tags accompany fixed instructions. Review the preview for private details. The model chooses ordering and tone. Local templates use verbatim facts. No tools, health pings, retries or automatic model changes.

SQLite reserves one attempt per Asia/Kolkata calendar day before transmission. Valid usage reconciles the estimate. Uncertain attempts stay pending and count toward the lifetime USD 0.10 cap. The USD 0.05 notice fires once including reservations. Budget changes require confirmation in Budget. This ledger covers only this database. Other apps, copies and account balances are outside it. Keep your database across upgrades. Where available, a provider-enforced key spend cap adds protection. An ordinary spending alert alone does not stop requests.

[Structured provider errors](https://developers.openai.com/api/docs/guides/error-codes) distinguish key, access, credit, quota and temporary limits. Correct configuration and use Budget to re-enable paused requests. The optional Gmail worker can also deliver one notice per unresolved access or billing incident.

## Milestone 2 · Gmail alerts

Try **Demo → Alerts → Simulate assessment** offline. In Private, the separate CLI worker reads tracked application updates only after you configure OAuth. Opening Streamlit never starts the worker. JobPilot cannot reply to recruiters. The only email destination in the adapter is the verified owner of the linked mailbox.

1. Enable the Gmail API in Google Cloud, configure the consent screen and add yourself as a test user when required. Create a Desktop OAuth client for read access. Save its JSON locally as `private/client-read.json`. Create a separate Desktop client as `private/client-send.json` only if you want emailed alerts.
2. Run the read consent command below. Sign in to your intended Gmail account in the browser. The first successful read consent binds this database to that account. The [Gmail read-only scope](https://developers.google.com/workspace/gmail/api/auth/scopes) permits mailbox-wide reads. JobPilot limits its own searches to tracked company, title and requisition terms over 30 days, plus explicitly trusted threads. It ignores sent messages, attachments, drafts, spam and trash during classification.
3. Run a check or leave watch running. It polls every 15 minutes. Use **Private → Alerts** to review ambiguous messages and optionally trust a thread. Verify the account in your browser when following Gmail links. A matching company alone never establishes the role. Only a submitted application can automatically advance to employer replied.

```sh
uv run --locked python -m jobpilot.gmail authorize-read
uv run --locked python -m jobpilot.gmail check
uv run --locked python -m jobpilot.gmail watch
```

For optional self-email, separately authorize sending and identity verification with the same account. Choose one worker command. Email mode sends pending updates including the backlog. Digest mode batches them at the first poll at or after 8 PM Asia/Kolkata each day. Stop with Ctrl+C. For continuous operation while your PC is off you need an always-on runner with the same private data and permissions.

```sh
uv run --locked python -m jobpilot.gmail authorize-send
uv run --locked python -m jobpilot.gmail watch --delivery email
uv run --locked python -m jobpilot.gmail watch --delivery digest
```

Protect the local OAuth files, which include plaintext refresh tokens. Revoke access in your Google account to disconnect. [Google OAuth testing restrictions](https://developers.google.com/identity/protocols/oauth2) can expire external testing refresh tokens after seven days. Workspace administrators may block Gmail scopes. Repeat consent if required. No mailbox credentials belong in Git.

Schema version 2 adds message and thread IDs, classification, linked job, explicit deadline, timestamps, owner identity and a delivery queue. Original message bodies are processed in memory. Rules recognize common English phrasing and explicit ISO deadlines with UTC offsets. Unusual wording or HTML may be missed or misclassified. Verify deadlines against the original. A failed or interrupted send stays uncertain. Check Sent before confirming delivery or explicitly allowing another attempt. Replaying the same Gmail message ID cannot generate another alert.

## Milestone 3 · Public discovery

Open **Private → Discover**. The offline demo never contacts a job board or GitHub. Every preview requires an explicit request. No API key, paid model, GitHub login or background discovery is involved.

### Find internships

1. Choose an employer whose public board you may use. For a Greenhouse board at `https://job-boards.greenhouse.io/example`, enter `example` as the token, plus the company name you want to record. The example is illustrative.
2. **Preview board** reads the [Greenhouse Job Board API](https://developers.greenhouse.io/job-board.html#list-jobs) with a single public listing GET including descriptions. Filters run locally. The default view looks for internship titles and India, selected Indian city or remote hints. Clear filters to see other locations and titles. A remote label can include restrictions.
3. Review the posting, description and HTTPS destination, then choose **Import selected listing**. The provider posting ID and requisition are distinct. Reimport keeps existing records and your edits. Unknown eligibility stays in review. The original location label remains visible in Listings so you can verify location and work mode separately. An update timestamp does not establish when the role was posted.
4. Verify the deadline, acceptance criteria and current availability yourself. Previews are snapshots. A missing listing on a later check does not automatically close an application. Paste jobs or import CSV in Listings for other providers. Submission remains manual.

### Review a public project

Enter one public `owner/repository` at a time. The app reads [repository metadata and language totals](https://docs.github.com/en/rest/repos/repos#list-repository-languages) plus an optional [README](https://docs.github.com/en/rest/repos/contents#get-a-repository-readme). It displays up to 1,500 README characters as plain text. Language totals describe the whole repository. Forks, team descriptions and dependencies cannot establish your authorship or proficiency.

Write your contribution in your own words. **Send to local profile review** stores your statement, repository URL, retrieval time and README blob identifier when available. Only a separate confirmation in Profile makes it available for scoring and draft preparation. The model can select tone and excerpt order only. Unexpected output fields and changed evidence are rejected.

Both adapters use fixed HTTPS API hosts, bounded response sizes and GET timeouts. They stop on redirects, denied access or [rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api). A failed connection or transient server error allows two retries with backoff. Respect each provider's terms and wait for access to reset before another request.

Optional CLI equivalents use the private workspace. Replace all sample identifiers with your selections. Only the command with `--import-id` writes a listing.

```sh
uv run --locked python -m jobpilot.discovery greenhouse example "Example Company" --keyword python
uv run --locked python -m jobpilot.discovery greenhouse example "Example Company" --all
uv run --locked python -m jobpilot.discovery greenhouse example "Example Company" --import-id 123
uv run --locked python -m jobpilot.discovery github owner/repository
```

## Milestone 4 · Review and manual submission

For employer portals, open the portal, fill in fields, attach files and submit yourself. Manual approval records your local decision. It does not grant access to an employer system. A public listing URL or a Gmail connection cannot authorize portal submission.

1. Open **Application**, select an eligible role and prepare a current local kit. Inspect the official listing and all portal questions. The approval screen uses the displayed local draft. Optional OpenAI polish remains a separate suggestion.
2. Set the question count and enter every required question and answer. Select the exact PDF or DOCX files you intend to attach, up to 10 MB each. Blank or duplicate questions and missing or placeholder answers block approval. JobPilot cannot see the portal, so you must verify that the list is complete. Never enter passwords, payment details or access codes.
3. Check the company, role, requisition, destination URL, draft, answers, filenames, sizes and SHA-256 fingerprints. Confirm the details and choose **Approve this exact application**. Approval can be withdrawn. Changes to the reviewed information require fresh approval. If you change a local file, reselect it to refresh the uploaded snapshot.
4. **Start manual handoff** rechecks eligibility and the saved kit, consumes the approval and records an open attempt before showing the link. The demo disables external links. In Private, verify the final destination and submit once yourself. Stop if any details change. JobPilot cannot prevent clicks or edits on a separate site.
5. Record the outcome in **Application**. **Submitted** requires a receipt reference or personal attestation. Choose **uncertain** if the portal times out or you cannot confirm success. After an interruption, return to the same role to reconcile it. Only choose **not sent** after verifying no submission occurred. That decision allows a fresh review and approval. JobPilot never retries a submission.

Existing applications submitted outside this workflow can still be recorded manually with proof. While a handoff is unresolved, normal status changes are blocked in both the CLI and UI. A recorded submission or employer reply blocks another handoff for that canonical job.

SQLite schema version 3 adds handoff IDs, review fingerprints, phases, timestamps and confirmation evidence. It preserves earlier data. Portal answers and attachment bytes are held in the local UI session and excluded from the handoff table. Re-enter answers and reselect files if session state is lost before starting. The original resume is untouched. Keep receipt references short and private.

## Storage and checks

Both personalized build prompts are private and ignored by Git. Keep all personal files under ignored `private/`. SQLite is plaintext. Protect the directory and backups with OS permissions. Avoid sharing terminal output. Never commit personal documents or secrets.

- `jobpilot/core.py` shares validation, ranking, import, kit and tracking logic between `app.py` and `jobpilot/__main__.py`.
- `jobpilot/schema.sql` initializes SQLite schema version 1. Profile, suggestions and verified evidence are separate. Jobs retain source snapshots and receipt times. Duplicate source and posting IDs take precedence, followed by normalized URLs with matching company and requisition. Possible duplicates remain visible for review. Matches are recalculated. Drafts preserve evidence and job snapshots. Each job has one current application and an event history.
- `jobpilot/polish.py` uses limits, ledger, cache and notification tables. Tests mock the provider.

```sh
uv run --locked python -m pytest -q
uv run --locked ruff check jobpilot app.py tests
uv run --locked python tests/smoke.py
```

The smoke test starts a temporary loopback server, checks health and shuts it down. The UI test uses Streamlit AppTest. No real credentials are needed.
