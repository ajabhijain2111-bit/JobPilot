# Personal approvals from a phone

The discovery spreadsheet holds public leads. Grant the intended personal account viewer access to that one spreadsheet. Keep all application data and script ownership in the personal account. The user who installs the triggers is the sender.

## Build once on the private PC

Run `.\.venv\Scripts\python -m jobpilot.personal SEARCH_SPREADSHEET_ID` from the JobPilot directory with the reviewed private profile in place. Open `private/Personal-Setup.html`. Both generated files contain personal data, including embedded PDFs. Never upload them to a shared project, the discovery spreadsheet, a repository, or chat.

Use the setup page to copy the private installer into a new standalone [Apps Script project](https://script.new) owned by the personal Gmail account. Keep that project private. Select installPersonal and click Run. Review access to your email address, Drive, spreadsheets, triggers and sending email. Google Drive access is broad because the script creates and verifies private PDF files. The script uses MailApp and requests no inbox reading. Open the private workbook linked in the execution log. Do not create multiple installations. Rerun installation in the same project to replace its triggers without discarding the ledger. Changes to the approved profile require a fresh local build and replacement in that same project.

## Use

Sync runs on installation and hourly. Home B2 controls personal processing. Clearing the discovery sheet checkbox also blocks new personal imports and sending. Both switches must be enabled to send. A send already in progress cannot be recalled. No scheduled check sends mail.

Inbox lists up to 50 new drafts per pass with at least one matching reviewed project. Similar employer and role pairs are grouped conservatively. A lead is not proof of eligibility. Open the desired row with its checkbox and switch to Review. Complete employer details and verify the posted application instructions including the email. For portal applications, use the listing link and download the PDF manually. Never guess an email. Confirm exact pay, hours, dates and other requirements. Check B16 to generate an expiring approval code. Enter that code in B18 to submit the exact email and PDF immediately. Review B19 for the outcome.

Approval is valid for 15 minutes and bound to the reviewed details and PDF. A reservation is saved before calling the mail service. Ambiguous attempts remain blocked. MailApp returns no provider message ID. Verify receipt and delivery separately. Check Gmail Sent before considering any manual action. The tracker imports prior local attempts at build time. Later PC and portal submissions are not automatically synchronized with the personal ledger. Use only one submission route for a role. Deleting the script or its properties can lose the ledger.

Run offline tests with `node --test sheets/Personal.test.cjs`. They never send messages.
