BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS email_applications(
    attempt INTEGER PRIMARY KEY REFERENCES handoffs(id),
    recipient TEXT NOT NULL,
    sender TEXT NOT NULL,
    attachment_digest TEXT NOT NULL,
    gmail_id TEXT UNIQUE
);
PRAGMA user_version=5;
COMMIT;
