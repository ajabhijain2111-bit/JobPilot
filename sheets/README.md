# Daily search in Google Sheets

This bound Apps Script checks public internship listings around 9 AM IST. The file owner runs the trigger. Keep the spreadsheet private. Editors can change its script and access script properties.

## First run

1. Open the Control tab of the JobPilot spreadsheet using its owner account. Open **Extensions → Apps Script** in a desktop browser.
2. Copy all of [JobPilot.gs](JobPilot.gs) using the GitHub copy button. Replace the starter code in Code.gs, then save. The script needs the existing Control and Listings tabs.
3. To include Jooble India, open **Project Settings → Script properties** and save the property `JOOBLE_IN_API_KEY` with the value from your local .env. Omit quotes and the variable name from the value. Keep this key out of spreadsheet cells, code and GitHub. Seven company boards work without it.
4. In the editor choose **installJobPilot** and click **Run**. Review Google's access prompt for this spreadsheet, external requests and managing triggers. The script has no Gmail access. If your college blocks Apps Script, ask its administrator about access.
5. Check Control for the last run, counts and failed sources. Refresh the spreadsheet to see the JobPilot menu. Reinstalling replaces the existing daily trigger. Google schedules the trigger [within about 15 minutes](https://developers.google.com/apps-script/reference/script/clock-trigger-builder#nearMinute(Integer)) of the target.
6. Once a successful cloud run is visible, stop the separate PC search in JobPilot if you want only one scheduled search. Stopping one scheduler leaves the other unchanged.

## Daily use

- On mobile, clear **Control B2** to stop and check it to resume. A current request can finish. The next scheduled check picks up the change. Use the JobPilot menu on desktop to check immediately. To remove the timer completely, delete dailyJobPilot under Apps Script → Triggers.
- Listings are leads. Check pay, schedule, dates, the employer’s actual application channel and eligibility to work from India. Review potential duplicates posted under different URLs or IDs. The script appends new posting IDs and URLs without deleting history.
- To bring the results home, select **Listings → File → Download → Comma-separated values**. In the private PC app, open **Listings**, choose that CSV and click **Import file**. Matching source IDs reuse the tracker record and preserve prior applications. Resume preparation and individual email approval stay on the PC.
- The script does not automatically update from GitHub. Replace the code manually for future updates. Test using `node --test sheets/JobPilot.test.cjs` with Node 22 or later. The tests use simulated providers and Google services.
