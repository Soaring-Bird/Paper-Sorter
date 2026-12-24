-- Paper Sorter SQLite schema
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS papers (
    paper_id INTEGER PRIMARY KEY AUTOINCREMENT,
    creator TEXT NOT NULL,
    yr TEXT NOT NULL,
    task TEXT NOT NULL,
    subject TEXT NOT NULL,
    UNIQUE (creator, yr, task, subject)
);

CREATE TABLE IF NOT EXISTS questions (
    qn_id INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_id INTEGER NOT NULL,
    question_no INTEGER NOT NULL,
    module INTEGER,
    iq INTEGER,
    keywords TEXT,
    UNIQUE (paper_id, question_no),
    FOREIGN KEY (paper_id) REFERENCES papers (paper_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS responses (
    response_id INTEGER PRIMARY KEY AUTOINCREMENT,
    qn_id INTEGER NOT NULL,
    response TEXT,
    submitted_at TEXT,
    FOREIGN KEY (qn_id) REFERENCES questions (qn_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS question_notes (
    qn_id INTEGER PRIMARY KEY,
    tips TEXT,
    mistakes TEXT,
    FOREIGN KEY (qn_id) REFERENCES questions (qn_id) ON DELETE CASCADE
);
