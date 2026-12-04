-- Retired journal-only format, retained only to verify safe refusal.
PRAGMA page_size=4096;
PRAGMA foreign_keys=ON;
PRAGMA application_id=1095125586;
PRAGMA user_version=1;
CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE publishers(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE journals(id INTEGER PRIMARY KEY, title TEXT, issn_l TEXT,
    publisher_id INTEGER REFERENCES publishers(id));
CREATE TABLE identifiers(issn TEXT NOT NULL, journal_id INTEGER NOT NULL REFERENCES journals(id),
    PRIMARY KEY(issn, journal_id)) WITHOUT ROWID;
CREATE INDEX identifiers_by_journal ON identifiers(journal_id);
CREATE TABLE aliases(journal_id INTEGER NOT NULL REFERENCES journals(id),
    role TEXT NOT NULL CHECK(role IN ('alias', 'abbreviation')), name TEXT NOT NULL,
    PRIMARY KEY(journal_id, role, name)) WITHOUT ROWID;
CREATE TABLE name_keys(norm TEXT NOT NULL, journal_id INTEGER NOT NULL REFERENCES journals(id),
    PRIMARY KEY(norm, journal_id)) WITHOUT ROWID;
