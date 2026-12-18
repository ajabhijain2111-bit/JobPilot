# JobPilot AWS search

## Current local setup

Building the ZIP creates no AWS resources. Windows remains responsible for discovery until an explicit deployment passes a stopped-worker check. The dashboard’s **Stop daily search** and **Resume daily search** buttons work in both modes.

In AWS mode, EventBridge invokes a Python 3.12 Lambda at 03:30 UTC (09:00 IST). The function checks a private S3 control object before starting and between providers. It uses a conditional write to reserve one run per Indian calendar day. Resuming after an interrupted or failed run schedules the next daily search. A request already in progress may finish. Stop and resume change the generation so an interrupted worker cannot restart itself. Results already saved remain available.

Only search filters, public board settings, the worker code, optional Jooble search key, run markers and public job results belong in the AWS bucket. Gmail, OpenAI credentials, resume, personal details and application history stay local. Each actual email requires individual approval. The worker role can read the control object and search key and write run markers and results. The bucket blocks public access and uploads use S3 encryption. Anyone with access to read the key object can retrieve the key. Restrict bucket access.

## Rebuild locally

From D:\JobPilot in PowerShell, use a clean private/aws-linux directory when changing dependencies.

```powershell
uv sync --locked --extra aws
uv pip install --target private/aws-linux --python-platform x86_64-manylinux2014 --python-version 3.12 --only-binary :all: boto3==1.44.23 beautifulsoup4==4.15.0 pydantic==2.14.4 python-dotenv==1.2.4 requests==2.34.2
.\.venv\Scripts\python deploy\prepare.py
```

The builder writes private/jobpilot-lambda.zip using the worker module list and Linux dependency directory. Never put credentials or personal files in that directory. The ZIP contains no configured keys.

## Future activation only

**The following steps create chargeable resources when deployment is requested.** Review billing, region and permissions beforehand. The deployment targets Mumbai (ap-south-1). Use a dedicated AWS identity with the required CloudFormation, IAM role creation and pass-role, S3, Lambda and EventBridge permissions. Use [browser sign-in](https://docs.aws.amazon.com/signin/latest/userguide/command-line-sign-in.html) with the jobpilot profile. Never paste credentials into chat or save them in this repository.

```powershell
$aws = '.\private\aws-tools\cli\Amazon\AWSCLIV2\aws.exe'
& $aws login --profile jobpilot --region ap-south-1
& $aws sts get-caller-identity --profile jobpilot --region ap-south-1
.\.venv\Scripts\python deploy\prepare.py --deploy YOUR_12_DIGIT_ACCOUNT_ID --include-jooble
```

Replace the placeholder with the intended account number. Omit --include-jooble to run only public company boards. The first deployment creates a private bucket and JobPilotSearch stack. It verifies the worker returns stopped before switching the PC to import mode. The script refuses a second installation if private/aws.pending or private/aws.enabled exists. If installation fails, inspect the stack and the bucket named in private/aws.pending before retrying. A partially created bucket may already hold the Jooble key and incur charges.

After successful installation, run `.\schedule.ps1` once to set the Windows import to 09:20 IST and sign-in. Refresh Daily search and click **Resume daily search**. Use **Sync results** for an immediate import. Repeated imports preserve local applications. Stop before changing board settings, then use **Update AWS boards and filters** and resume. A temporary AWS sign-in may expire. Renew the jobpilot profile to use the controls and sync. AWS searches continue independently until stopped. A failed connection leaves the remote state unconfirmed.

## Shutdown and costs

Stop pauses discovery. Scheduled invocations still check the flag and storage persists. To remove AWS costs, stop searches, sync needed results, verify the account, delete the JobPilotSearch stack, then empty and delete only its dedicated bucket identified in private/aws.enabled. Remove the local marker only after confirming shutdown. Reinstall the Windows task with `.\schedule.ps1` and resume local search. See [Lambda pricing](https://aws.amazon.com/lambda/pricing/) and [S3 pricing](https://aws.amazon.com/s3/pricing/).
