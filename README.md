# Paper Sorter

Paper Sorter turns exam-paper PDFs into a searchable, tagged question bank. Upload a paper, let Tesseract OCR and crop each question into its own image + text pair, then browse, search, practise, and track responses in a local Flask web app.

It is a single-user study tool designed for HSC-style trial papers, where a paper filename identifies the school, subject, year, and task. Classification keywords and paper metadata are configurable.

## Features

- **PDF ingestion**: upload PDFs, review/delete suggested cover or instruction pages, then process the queue.
- **Question extraction**: OCR each page with Tesseract, detect `1.`, `Q1`, `Question 1` markers, crop and de-duplicate blank space, and save `question_N.png` + `question_N.txt` files.
- **Answer extraction**: process matching answer PDFs into `answer_N.png` + `answer_N.txt` files.
- **Keyword classification**: tag each question with a module / inquiry-question pair and matched keywords from a CSV rule set.
- **Browse and search**: filter by module or paper, with boolean (`and`/`or`) and quoted-phrase search over OCR text.
- **Random question and practice sets**: timer-based practice sessions, answer entry, and self-review against model answers.
- **Responses and notes**: keep multiple response versions per question plus per-question tips and mistakes.
- **Optional AI feedback**: send a response to Google Gemini for band-6-style feedback.
- **Optional teacher portal**: a separate Firebase Hosting page (`Feedback/`) for a teacher to review submissions and leave comments.
- **Optional analytics**: a Dash dashboard (`tools/visualisations.py`) over the question bank.

## Requirements

- Python 3.11+ (tested with Python 3.13).
- [Tesseract OCR](https://tesseract-ocr.github.io/tessdoc/Installation.html) available on `PATH` as `tesseract`.
- Internet access for the CDN assets used by the UI (Tailwind, Font Awesome, Chart.js, Inter font).
- Optional extras in `requirements-optional.txt` only if you enable AI feedback, Firebase sync, reclassification, or the analytics dashboard.

## Quick start

```bash
git clone https://github.com/Soaring-Bird/Paper-Sorter.git
cd Paper-Sorter

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# Set FLASK_SECRET_KEY in .env (generate with:
#   python -c "import secrets; print(secrets.token_hex(32))")

python app.py
# open http://127.0.0.1:7000/
```

The SQLite database (`main.db`) and data folders (`papers/`, `paper_dump/`, `static/temp/`) are created automatically and are ignored by git.

### Processing your first paper

1. Name the PDF as `CREATOR-SUBJECT-YEAR-TASK.pdf`, e.g. `ABC-BIO-2024-Trials.pdf`.
2. On the home page, upload the PDF. The editor opens with suggested pages to delete (cover pages, instructions); adjust if needed, fill in the metadata fields, and save.
3. The saved PDF appears in the processing queue. Click **Process Papers**.
   - **OCR Optimization** preprocesses pages for scanned PDFs (blur + adaptive threshold).
   - **Skip MCQs** starts at question 21 (useful for papers with 20 multiple-choice questions).
   - **Process Answers** extracts `answer_N.*` files instead of question files.
4. Browse the resulting questions from **Browse Questions**.

## Configuration

Settings are read from `.env` (loaded with `python-dotenv`) or the process environment.

| Variable | Default | Purpose |
|---|---|---|
| `FLASK_SECRET_KEY` | random per process | Session signing key. Set it for persistent sessions. |
| `HOST` / `PORT` | `127.0.0.1` / `7000` | Server bind address and port. |
| `FLASK_DEBUG` | `0` | Set to `1` for Flask debug mode (local development only). |
| `STUDENT_ID` / `STUDENT_NAME` | `local_student` / `Student` | Identity included in teacher-portal submissions. |
| `GEMINI_API_KEY` | unset | Enables optional AI feedback. |
| `GEMINI_MODEL` | `gemini-1.5-flash` | Gemini model used for feedback. |
| `FIREBASE_SERVICE_ACCOUNT_KEY_PATH` | unset | Path to a Firebase service-account JSON for teacher feedback sync. |
| `PAPER_SORTER_DB` | `main.db` | SQLite database path. |
| `PAPER_SORTER_PAPERS_DIR` | `papers/` | Processed question images/text. |
| `PAPER_SORTER_UPLOAD_DIR` | `paper_dump/` | Queue of edited PDFs awaiting processing. |
| `PAPER_SORTER_TEMP_DIR` | `static/temp/` | Upload/editor scratch files. |
| `PAPER_SORTER_CLASSIFIER_CSV` | `data/biology_keywords.csv` | Keyword classifier rules. |
| `PAPER_SORTER_MAX_UPLOAD_MB` | `100` | Maximum upload request size. |

## Classification rules

`data/biology_keywords.csv` is an example rule set for NSW HSC Biology. Each row is:

```csv
module,iq,keyword,keyword,...
5,1,external fertilisation,internal fertilisation,asexual,...
```

For a question, the classifier lowercases words, counts how many rule keywords appear as whole words/phrases, and picks the rule with the highest overlap. If no keyword matches, the question is saved without a module/iq. Pass a different CSV with `PAPER_SORTER_CLASSIFIER_CSV` to use your own subject.

The optional `tools/reclassify.py` re-runs TF-IDF classification against IQ definition text files in `iq_texts/` (not included). Install `requirements-optional.txt` and add your own definitions before running it.

## Project layout

```text
app.py                     Flask routes and UI endpoints
main.py                    PDF → OCR → crop → classify pipeline (also runnable as a CLI)
analyse.py                 Suggested page deletion during upload editing
schema.sql                 SQLite schema (papers, questions, responses, question_notes)
data/biology_keywords.csv  Example classifier rules
templates/                 Jinja templates
static/                    CSS, JS, favicon, manifest
tools/                     Optional reclassification and analytics tools
Feedback/                  Optional Firebase Hosting teacher feedback portal
docs/                      Processing pseudocode and data-flow diagram
tests/                     Unit tests for pipeline helpers
```

Run the pipeline headlessly with:

```bash
python main.py path/to/ABC-BIO-2024-Trials.pdf
```

## Optional features

### AI feedback

1. `pip install -r requirements-optional.txt`
2. Set `GEMINI_API_KEY` in `.env`.
3. Use the **AI Feedback** button on a question page. If the key or package is missing, the route returns a clear `503` message instead of failing.

### Teacher feedback portal (Firebase)

The Flask app can mirror a student's question + latest response to Firestore, and the static page in `Feedback/` lets a teacher read submissions and save comments/marks.

1. Create a Firebase project with Firestore and enable Firebase Hosting.
2. For the Flask app, download a service-account JSON (keep it out of git) and set `FIREBASE_SERVICE_ACCOUNT_KEY_PATH` (or `GOOGLE_APPLICATION_CREDENTIALS`). `pip install -r requirements-optional.txt` for `firebase-admin`.
3. For the portal:
   ```bash
   cp Feedback/public/firebase-config.example.js Feedback/public/firebase-config.js
   # fill in your Firebase web app config values
   cd Feedback && firebase deploy --only hosting
   ```
4. Lock down Firestore security rules before hosting. The portal is a standalone page with its own access model; the local Flask app itself has no login.

Without Firebase configured, the **Send to Teacher** action logs a message and redirects without error.

### Analytics dashboard

```bash
pip install -r requirements-optional.txt
python tools/visualisations.py
```

## Testing

```bash
pip install -r requirements-dev.txt
pytest
```

Unit tests cover filename parsing, marker filtering, classifier overlap, rule loading, and database upserts; they do not require Tesseract or a network connection.

## Scope and privacy

- Paper Sorter is a **local, single-user** app. It has no authentication, CSRF protection, or multi-user isolation. Do not expose it to an untrusted network without putting authentication and HTTPS in front of it (e.g. a reverse proxy).
- Uploaded PDFs, OCR text, question images, responses, notes, and the SQLite database are user data and are gitignored. Only upload papers you are allowed to use; exam papers are frequently third-party copyrighted material.
- The bundled `data/biology_keywords.csv` is an example keyword list, not exam content.
- Secrets belong in `.env` or your environment, never in git. `.gitignore` excludes `.env`, service-account JSON files, and the Firebase web config.

## Limitations

- OCR quality depends on the PDF and Tesseract; the marker detector uses heuristics (sequential numbering, vertical spacing, year-like numbers) and may need manual correction or OCR editing.
- The classifier is keyword-overlap based. It is intentionally simple and subject-agnostic once you supply your own CSV.
- Question numbering assumes multiple-choice questions are 1–20 and short answers are 21+ (`Skip MCQs` / short-answer filters).
- UI styling loads from CDNs; the interface will look unstyled when offline.

## License

MIT — see [LICENSE](LICENSE).
