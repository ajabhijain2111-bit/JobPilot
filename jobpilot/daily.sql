BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS daily_control(
 id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 0, generation INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO daily_control(id) VALUES (1);
CREATE TABLE IF NOT EXISTS boards(
 provider TEXT, token TEXT, company TEXT, enabled INTEGER DEFAULT 1,
 PRIMARY KEY(provider,token)
);
INSERT OR IGNORE INTO boards(provider,token,company) VALUES
 ('greenhouse','enterpret','Enterpret'),
 ('lever','hevodata','Hevo Data'),
 ('lever','Wayground','Wayground'),
 ('lever','merklescience','Merkle Science'),
 ('ashby','composio','Composio'),
 ('ashby','airbound','Airbound'),
 ('ashby','atlys','Atlys');
CREATE TABLE IF NOT EXISTS searches(
 id INTEGER PRIMARY KEY, day TEXT, started TEXT, finished TEXT, state TEXT, generation INTEGER
);
CREATE TABLE IF NOT EXISTS search_results(
 run INTEGER REFERENCES searches, board TEXT, matches INTEGER, added INTEGER, status TEXT,
 PRIMARY KEY(run,board)
);
CREATE TABLE IF NOT EXISTS found(
 job INTEGER PRIMARY KEY REFERENCES jobs, first_run INTEGER REFERENCES searches, last_run INTEGER REFERENCES searches
);
CREATE TABLE IF NOT EXISTS jooble_calls(day TEXT PRIMARY KEY, used INTEGER DEFAULT 0);
PRAGMA user_version=4;
COMMIT;
