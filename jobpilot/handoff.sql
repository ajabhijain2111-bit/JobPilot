BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS handoffs(
    id INTEGER PRIMARY KEY,
    job INTEGER NOT NULL REFERENCES jobs,
    digest TEXT NOT NULL,
    phase TEXT NOT NULL CHECK(phase IN ('approved','invalidated','started','uncertain','submitted','not sent')),
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    proof TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS active_handoff ON handoffs(job)
    WHERE phase IN ('approved','started','uncertain','submitted');
CREATE INDEX IF NOT EXISTS job_history ON events(job,status);
CREATE TRIGGER IF NOT EXISTS invalidate_edited_listing
AFTER UPDATE OF data ON jobs WHEN OLD.data <> NEW.data
BEGIN
    UPDATE handoffs SET phase='invalidated',updated=strftime('%Y-%m-%dT%H:%M:%fZ','now')
        WHERE job=NEW.id AND phase='approved';
END;
PRAGMA user_version=3;
COMMIT;
