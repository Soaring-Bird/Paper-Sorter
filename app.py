import os
import sqlite3
import re
import math
import random
import secrets
import shutil
from datetime import date, timedelta, datetime

from dotenv import load_dotenv
from flask import Flask, render_template, request, redirect, url_for, session, g, send_from_directory, jsonify
from werkzeug.utils import secure_filename
try:
    import pymupdf as fitz  # PyMuPDF >= 1.24 preferred module name
except ImportError:  # Older PyMuPDF releases
    import fitz
from pypdf import PdfReader, PdfWriter

try:
    import firebase_admin
    from firebase_admin import credentials, firestore
except ImportError:  # Optional dependency: teacher feedback sync
    firebase_admin = None
    credentials = None
    firestore = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))


def _env_path(name, default):
    """Read a path from the environment, resolving relative paths against BASE_DIR."""
    value = os.environ.get(name, "").strip()
    if not value:
        return default
    value = os.path.expanduser(value)
    return value if os.path.isabs(value) else os.path.join(BASE_DIR, value)


# --- Configuration ---
DATABASE = _env_path("PAPER_SORTER_DB", os.path.join(BASE_DIR, "main.db"))
PAPERS_DIR = _env_path("PAPER_SORTER_PAPERS_DIR", os.path.join(BASE_DIR, "papers"))
CLASSIFIER_CSV = _env_path("PAPER_SORTER_CLASSIFIER_CSV", os.path.join(BASE_DIR, "data", "biology_keywords.csv"))
FIREBASE_SERVICE_ACCOUNT_KEY_PATH = _env_path("FIREBASE_SERVICE_ACCOUNT_KEY_PATH", "")
STUDENT_ID = os.environ.get("STUDENT_ID", "local_student")
STUDENT_NAME = os.environ.get("STUDENT_NAME", "Student")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-1.5-flash").strip() or "gemini-1.5-flash"

ALLOWED_EXTENSIONS = {"pdf"}

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
if not os.environ.get("FLASK_SECRET_KEY"):
    print("WARNING: FLASK_SECRET_KEY is not set. Using a random key for this process; set it in .env for persistent sessions.")

app.config["UPLOAD_FOLDER"] = _env_path("PAPER_SORTER_UPLOAD_DIR", os.path.join(BASE_DIR, "paper_dump"))
app.config["TEMP_FOLDER"] = _env_path("PAPER_SORTER_TEMP_DIR", os.path.join(BASE_DIR, "static", "temp"))
app.config["MAX_CONTENT_LENGTH"] = int(os.environ.get("PAPER_SORTER_MAX_UPLOAD_MB", "100")) * 1024 * 1024
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
os.makedirs(app.config["TEMP_FOLDER"], exist_ok=True)
os.makedirs(PAPERS_DIR, exist_ok=True)


def init_firebase():
    """Initialize the optional Firebase Firestore client. Returns None when unconfigured."""
    if firebase_admin is None:
        return None
    adc_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "")
    try:
        if adc_path and os.path.exists(adc_path):
            firebase_admin.initialize_app(credentials.ApplicationDefault())
            print("Firebase initialized using Application Default Credentials.")
        elif FIREBASE_SERVICE_ACCOUNT_KEY_PATH and os.path.exists(FIREBASE_SERVICE_ACCOUNT_KEY_PATH):
            firebase_admin.initialize_app(credentials.Certificate(FIREBASE_SERVICE_ACCOUNT_KEY_PATH))
            print(f"Firebase initialized using service account key: {FIREBASE_SERVICE_ACCOUNT_KEY_PATH}")
        else:
            print("Firebase is not configured; teacher feedback sync is disabled.")
            return None
        return firestore.client()
    except ValueError:
        # initialize_app was already called (e.g. Flask debug reloader).
        return firestore.client()
    except Exception as e:
        print(f"Firebase initialization failed: {e}")
        return None


firestore_db = init_firebase()

SCHEMA_PATH = os.path.join(BASE_DIR, "schema.sql")


def init_db():
    """Ensure the SQLite database exists and has the expected schema."""
    with sqlite3.connect(DATABASE) as conn:
        with open(SCHEMA_PATH, "r", encoding="utf-8") as schema_file:
            conn.executescript(schema_file.read())


init_db()


def get_db():
    """Gets the database connection from the application context."""
    db_conn = getattr(g, '_database', None)
    if db_conn is None:
        db_conn = g._database = sqlite3.connect(DATABASE)
        db_conn.row_factory = sqlite3.Row  # Return rows as dictionary-like objects
        db_conn.execute("PRAGMA foreign_keys = ON")
    return db_conn

@app.teardown_appcontext
def close_connection(exception):
    """Closes the database connection at the end of the request."""
    db_conn = getattr(g, '_database', None)
    if db_conn is not None:
        db_conn.close()

# In app.py
# In app.py

# ... (keep all your other imports and code) ...

@app.context_processor
def inject_dashboard_data():
    """Provides useful, actionable statistics to all templates."""
    dashboard_data = {
        'total_questions': 0,
        'total_answered_count': 0,
        'streak_days': 0,
        'responses_this_week': 0,
        'activity_data': {'labels': [], 'counts': []},
        'improvement_areas': {'labels': [], 'counts': []},
        'last_five_responses': [],
        'module_progress': []
    }
    try:
        db_conn = get_db()
        cursor = db_conn.cursor()

        # --- KEY METRIC: Counts ---
        cursor.execute("SELECT COUNT(*) FROM questions")
        total_questions = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(DISTINCT qn_id) FROM responses")
        total_answered = cursor.fetchone()[0]
        dashboard_data['total_questions'] = total_questions
        dashboard_data['total_answered_count'] = total_answered

        # --- KEY METRIC: Responses This Week ---
        start_of_week = date.today() - timedelta(days=6)
        cursor.execute(
            "SELECT COUNT(*) FROM responses WHERE DATE(submitted_at) >= ?", (start_of_week.isoformat(),)
        )
        dashboard_data['responses_this_week'] = cursor.fetchone()[0]

        # --- KEY METRIC: Study Streak ---
        cursor.execute("SELECT DISTINCT DATE(submitted_at) as day FROM responses ORDER BY day DESC")
        submission_days = [date.fromisoformat(row['day']) for row in cursor.fetchall()]
        if submission_days:
            today = date.today()
            streak = 0
            if submission_days[0] == today or submission_days[0] == today - timedelta(days=1):
                streak = 1
                for i in range(len(submission_days) - 1):
                    if submission_days[i+1] == submission_days[i] - timedelta(days=1):
                        streak += 1
                    else:
                        break
            dashboard_data['streak_days'] = streak
            
        # --- INSIGHT: Recent Activity (Last 7 days) ---
        activity_dates = [start_of_week + timedelta(days=i) for i in range(7)]
        dashboard_data['activity_data']['labels'] = [d.strftime('%b %d') for d in activity_dates]
        cursor.execute("""
            SELECT DATE(submitted_at) as day, COUNT(*) as count
            FROM responses WHERE DATE(submitted_at) >= ? GROUP BY day
        """, (start_of_week.isoformat(),))
        activity_counts = {row['day']: row['count'] for row in cursor.fetchall()}
        dashboard_data['activity_data']['counts'] = [activity_counts.get(d.isoformat(), 0) for d in activity_dates]

        # --- INSIGHT: Areas for Improvement (Least Answered Module/IQs) ---
        cursor.execute("""
            SELECT q.module || '.' || q.iq AS module_iq, COUNT(r.qn_id) AS response_count
            FROM questions q
            LEFT JOIN responses r ON q.qn_id = r.qn_id
            WHERE q.module IS NOT NULL AND q.iq IS NOT NULL
            GROUP BY module_iq ORDER BY response_count ASC, module_iq ASC LIMIT 5
        """)
        improvement_results = cursor.fetchall()
        if improvement_results:
            dashboard_data['improvement_areas']['labels'] = [row['module_iq'] for row in improvement_results]
            dashboard_data['improvement_areas']['counts'] = [row['response_count'] for row in improvement_results]

        # --- INSIGHT: Last 5 Responses ---
        cursor.execute("""
            SELECT r.qn_id, r.submitted_at, p.creator, p.yr, q.question_no, q.keywords
            FROM responses r JOIN questions q ON r.qn_id = q.qn_id JOIN papers p ON q.paper_id = p.paper_id
            ORDER BY r.submitted_at DESC LIMIT 5
        """)
        last_five = []
        for row in cursor.fetchall():
            # [FIX] Use the imported `datetime` class directly
            submitted_dt = datetime.fromisoformat(row['submitted_at'])
            time_diff = datetime.now() - submitted_dt
            
            if time_diff.days > 0: human_time = f"{time_diff.days}d ago"
            elif time_diff.seconds > 3600: human_time = f"{time_diff.seconds // 3600}h ago"
            else: human_time = f"{time_diff.seconds // 60}m ago"
            last_five.append({**row, 'submitted_at_human': human_time})
        dashboard_data['last_five_responses'] = last_five

        # --- NEW: Module-Specific Progress ---
        cursor.execute("""
            SELECT module, COUNT(*) as total FROM questions
            WHERE module IS NOT NULL GROUP BY module
        """)
        totals_per_module = {row['module']: row['total'] for row in cursor.fetchall()}

        cursor.execute("""
            SELECT q.module, COUNT(DISTINCT r.qn_id) as answered FROM responses r
            JOIN questions q ON r.qn_id = q.qn_id
            WHERE q.module IS NOT NULL GROUP BY q.module
        """)
        answered_per_module = {row['module']: row['answered'] for row in cursor.fetchall()}

        module_progress_list = []
        for module, total in sorted(totals_per_module.items()):
            answered = answered_per_module.get(module, 0)
            percent = round((answered / total) * 100) if total > 0 else 0
            module_progress_list.append({
                'module': module,
                'total': total,
                'answered': answered,
                'percent': percent
            })
        dashboard_data['module_progress'] = module_progress_list

    except Exception as e:
        print(f"Error fetching dashboard data: {e}")
 
    return dict(dashboard=dashboard_data)

# ... (the rest of your app.py file remains the same) ...
# --- Helper Functions ---
def allowed_file(filename):
    """Checks if the file extension is allowed."""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def get_question_paths(creator, subject, yr, task, question_no):
    """Generates standardized file paths for a question, separating FS and URL paths."""
    # Component relative to the papers directory (for URL generation and send_from_directory)
    url_relative_folder = f"{creator}-{subject}-{yr}-{task}".replace("\\", "/")
    fs_folder = os.path.join(PAPERS_DIR, url_relative_folder)
    return {
        "fs_im_path": os.path.join(fs_folder, f"question_{question_no}.png"),
        "fs_txt_path": os.path.join(fs_folder, f"question_{question_no}.txt"),
        "fs_answer_im_path": os.path.join(fs_folder, f"answer_{question_no}.png"),
        "fs_answer_txt_path": os.path.join(fs_folder, f"answer_{question_no}.txt"),
        "url_im_path_component": os.path.join(url_relative_folder, f"question_{question_no}.png").replace("\\", "/"),
        "url_answer_im_path_component": os.path.join(url_relative_folder, f"answer_{question_no}.png").replace("\\", "/"),
        "url_txt_path_component": os.path.join(url_relative_folder, f"question_{question_no}.txt").replace("\\", "/"),
        "url_answer_txt_path_component": os.path.join(url_relative_folder, f"answer_{question_no}.txt").replace("\\", "/")}

def get_question_details(qn_id):
    """Fetches comprehensive details for a specific question ID, handling missing paths."""
    db_conn = get_db()
    cursor = db_conn.cursor()
    cursor.execute("""
        SELECT q.qn_id, q.question_no, q.module, q.iq, q.keywords,
               p.creator, p.yr, p.task, p.subject
        FROM questions q JOIN papers p ON q.paper_id = p.paper_id
        WHERE q.qn_id = ?
    """, (qn_id,))
    question_row = cursor.fetchone()
    if not question_row:
        print(f"Warning: No database entry found for qn_id {qn_id}")
        return None

    question = dict(question_row)
    # Ensure basic details are present before generating paths
    if not all(key in question for key in ['creator', 'subject', 'yr', 'task', 'question_no']):
         print(f"Warning: Missing essential paper/question details for qn_id {qn_id}")
         return None # Cannot generate paths without these

    paths = get_question_paths(question['creator'], question['subject'], question['yr'], question['task'], question['question_no'])
    question["im_path"] = paths.get("url_im_path_component", "") # Use .get() with default
    question["answer_im_path"] = paths.get("url_answer_im_path_component", "") # Use .get() with default
    fs_answer_im_path = paths.get("fs_answer_im_path") # Get path or None
    question["has_answer_image"] = bool(fs_answer_im_path and os.path.exists(fs_answer_im_path))
    fs_answer_txt_path = paths.get("fs_answer_txt_path") # Get path or None
    question["has_answer_ocr"] = bool(fs_answer_txt_path and os.path.exists(fs_answer_txt_path))
    # Read text files safely using .get() for paths
    for key, fs_path_key in [("txt_content", "fs_txt_path"), ("answer_txt_content", "fs_answer_txt_path")]:
        question[key] = "" # Ensure key exists with default value
        file_path = paths.get(fs_path_key) # Get path safely
        if not file_path: # Skip if path key wasn't even generated
            continue
        if key == "answer_txt_content" and not question["has_answer_ocr"]:
            continue
        if os.path.exists(file_path): # Check existence *after* getting path
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    question[key] = f.read()
            except Exception as e:
                print(f"Error reading file {file_path}: {e}")
                question[key] = f"Error reading file."
    cursor.execute("SELECT response FROM responses WHERE qn_id = ? ORDER BY submitted_at DESC LIMIT 1", (qn_id,)) # Fetch latest response
    response_row = cursor.fetchone()
    question["has_response"] = response_row is not None
    question["response"] = response_row['response'] if response_row else ""
    question["student_id"] = STUDENT_ID
    question["student_name"] = STUDENT_NAME
    question["paper_unique_id"] = f"{question.get('creator', 'Unknown')}-{question.get('subject', 'Unknown')}-{question.get('yr', 'Unknown')}-{question.get('task', 'Unknown')}"
    db_conn = get_db()
    cursor = db_conn.cursor()
    cursor.execute("SELECT tips, mistakes FROM question_notes WHERE qn_id = ?", (qn_id,))
    notes_row = cursor.fetchone()
    question['tips'] = notes_row['tips'] if notes_row and notes_row['tips'] else ""
    question['mistakes'] = notes_row['mistakes'] if notes_row and notes_row['mistakes'] else ""
    return question

# Add these two new functions

def send_question_to_firebase(qn_id):
    """
    Fetches question and response data from local SQLite DB and sends to Firebase Firestore.
    Uses a deterministic Firebase submission ID based on student and paper details.
    Reads from SQLite DB, writes to Firebase Firestore.
    """
    # Check if Firebase Firestore client was initialized successfully
    if firestore_db is None:
        print("Firebase Firestore client not initialized. Cannot send data.")
        return False

    # Get all necessary details from the local SQLite DB
    question_details = get_question_details(qn_id) # This gets the LATEST response text
    if not question_details:
        print(f"Could not get question details for qn_id {qn_id} from local DB. Cannot send to Firebase.")
        return False

    # --- Interaction with Firebase Firestore starts here ---

    try:
        submission_firebase_id = f"{question_details.get('student_id', 'unknown_student')}_{question_details.get('paper_unique_id', 'unknown_paper')}".replace('.', '_').replace('/', '_').replace('\\', '_').replace(' ', '-')
        submission_ref = firestore_db.collection('submissions').document(submission_firebase_id)
        submission_metadata = {
            "studentId": question_details.get("student_id", "unknown_student"),
            "studentName": question_details.get("student_name", "Unknown Student"),
            "paperName": question_details.get("paper_unique_id", "Unknown Paper"),
            "lastUpdated": firestore.SERVER_TIMESTAMP,
        }
        submission_doc = submission_ref.get()
        if not submission_doc.exists:
             submission_metadata["createdAt"] = firestore.SERVER_TIMESTAMP
        submission_ref.set(submission_metadata, merge=True)
        # print(f"Ensured Firebase submission document exists: {submission_firebase_id}")

        question_firebase_id = str(question_details.get('question_no', qn_id))
        question_ref = submission_ref.collection('questions').document(question_firebase_id)
        question_data = {
            "questionNumber": question_details.get('question_no', 'N/A'),
            "questionText": question_details.get('txt_content', 'No text available.'),
            "studentResponse": question_details.get('response', 'No response submitted.'), # This is the latest response
            "localQnId": qn_id,
        }
        question_ref.set(question_data, merge=True)
        print(f"Successfully sent Q{question_details.get('question_no', qn_id)} (local ID {qn_id}) with latest response to Firebase submission {submission_firebase_id}")
        return True

    except Exception as e:
        print(f"Error sending data to Firebase for local qn_id {qn_id}: {e}")
        return False


def get_feedback_from_firebase(student_id):
    """
    Retrieves teacher comments for this student's submissions from Firebase Firestore.
    Returns a dictionary mapping local qn_id (as stored in Firebase) to feedback data.
    Reads from Firebase Firestore.
    """
    if firestore_db is None:
        print("Firebase Firestore client not initialized. Cannot get feedback.")
        return {}

    feedback_map = {}
    try:
        submissions_query = firestore_db.collection('submissions').where('studentId', '==', student_id).stream()
        for sub_doc in submissions_query:
            submission_firebase_id = sub_doc.id
            questions_query = sub_doc.reference.collection('questions').where('teacherComment', '!=', '').stream()
            for q_doc in questions_query:
                q_data = q_doc.to_dict()
                local_qn_id = q_data.get("localQnId")
                if local_qn_id is not None:
                    feedback_map[local_qn_id] = {
                        "teacherComment": q_data.get("teacherComment", ""),
                    }
    except Exception as e:
        print(f"Error getting feedback from Firebase: {e}")
        return {}
    return feedback_map

@app.route('/send_to_teacher/<int:qn_id>', methods=['POST'])
def send_to_teacher(qn_id):
    """
    Handles the request to send a specific question and its LATEST student response to Firebase.
    """
    print(f"Attempting to send qn_id {qn_id} to teacher via Firebase...")
    success = send_question_to_firebase(qn_id) # This function now sends the LATEST response by default
    if success:
        print(f"Successfully triggered send for qn_id {qn_id}.")
    else:
        print(f"Failed to send qn_id {qn_id} to Firebase.")
    return redirect(url_for('view_responses'))

def _cleanup_temp_files(original_filename, secure_base_filename):
    """Removes temp PDF and its associated image folder."""
    temp_path = os.path.join(app.config['TEMP_FOLDER'], original_filename)
    image_folder_abs = os.path.join(app.config['TEMP_FOLDER'], f"{secure_base_filename}_images")
    try:
        if os.path.exists(temp_path): os.remove(temp_path)
        print(f"Removed temp file: {temp_path}")
    except OSError as e: print(f"Error removing temp file {temp_path}: {e}")
    try:
        if os.path.exists(image_folder_abs): shutil.rmtree(image_folder_abs)
        print(f"Removed image directory: {image_folder_abs}")
    except OSError as e: print(f"Error removing image directory {image_folder_abs}: {e}")

@app.route('/')
def index():
    """Displays the main index page with paper lists."""
    db_conn = get_db()
    cursor = db_conn.cursor()
    cursor.execute("SELECT paper_id, creator, subject, yr, task FROM papers")
    papers_metadata = cursor.fetchall()
    processed_papers = []
    upload_folder = app.config['UPLOAD_FOLDER']
    try:
        if os.path.exists(upload_folder):
            processed_papers = sorted([
                f for f in os.listdir(upload_folder)
                if os.path.isfile(os.path.join(upload_folder, f)) and allowed_file(f) # Use allowed_file
            ])
    except Exception as e: print(f"Error listing files in {upload_folder}: {e}")
    
    return render_template(
        'index.html',
        papers=papers_metadata,
        processed_papers=processed_papers,
        processed_papers_count=len(processed_papers)
    )

@app.route('/add_papers', methods=['POST'])
def add_papers():
    """Handles PDF uploads and redirects to the editor for the first file."""
    if 'pdf_files' not in request.files:
        return "No file part", 400

    files = request.files.getlist('pdf_files')
    if not files or files[0].filename == '': # Check if list is empty or first file is empty
        return "No selected file", 400

    uploaded_files = []
    for file in files:
        if file and allowed_file(file.filename):
            filename = secure_filename(file.filename)
            temp_path = os.path.join(app.config['TEMP_FOLDER'], filename)
            try:
                file.save(temp_path)
                uploaded_files.append(filename)
            except Exception as e:
                print(f"Error saving temp file {temp_path}: {e}")
                return f"Error saving file: {e}", 500
        elif file: # File exists but is not allowed type
            return "Invalid file type. Only PDFs are allowed.", 400
        # Ignore empty file parts if multiple are submitted

    if uploaded_files:
        return redirect(url_for('edit_pdf', filename=uploaded_files[0]))

    return redirect(url_for('index')) # Redirect if no valid files uploaded

@app.route('/edit_pdf', methods=['GET', 'POST'])
def edit_pdf():
    """Handles PDF page editing: display, analysis, and saving."""
    filename = request.args.get('filename')
    if not filename or os.path.basename(filename) != filename:
        return redirect(url_for('index'))

    secure_base_filename = secure_filename(os.path.splitext(filename)[0])
    temp_path = os.path.join(app.config['TEMP_FOLDER'], filename)
    image_folder_abs = os.path.join(app.config['TEMP_FOLDER'], f"{secure_base_filename}_images")
    image_folder_rel = os.path.join('temp', f"{secure_base_filename}_images")

    if not os.path.exists(temp_path):
        print(f"Temp file missing on entry: {temp_path}")
        return redirect(url_for('index'))

    # --- POST Request (Save Changes) ---
    if request.method == 'POST':
        print("Processing POST request for saving PDF...")
        delete_pages_str = request.form.getlist('delete_pages')
        creator = request.form.get('creator', '').strip()
        subject = request.form.get('subject', '').strip()
        year = request.form.get('year', '').strip()
        paper_type = request.form.get('paper_type', '').strip()

        required_fields = {'Creator': creator, 'Subject': subject, 'Year': year, 'Paper Type': paper_type}
        missing_fields = [name for name, value in required_fields.items() if not value]

        # --- Error Handling Function (Internal) ---
        def render_edit_error(error_msg):
            page_image_urls = []
            if os.path.exists(image_folder_abs):
                try:
                    page_images = sorted([f for f in os.listdir(image_folder_abs) if f.startswith('page_') and f.lower().endswith('.png')],
                                         key=lambda x: int(re.search(r'page_(\d+)\.png$', x).group(1)))
                    page_image_urls = [os.path.join(image_folder_rel, img).replace("\\", "/") for img in page_images]
                except Exception as e: print(f"Error re-listing images on POST error: {e}")
            return render_template('edit_pdf.html', filename=filename, page_image_urls=page_image_urls,
                                   suggested_deletions=[], error=error_msg, form_data=request.form)

        if missing_fields:
            return render_edit_error(f"Missing required fields: {', '.join(missing_fields)}.")

        raw_new_filename = f"{creator}-{subject}-{year}-{paper_type}"
        new_filename_base_secure = secure_filename(raw_new_filename) or "edited_pdf" # Fallback
        new_filename_pdf = f"{new_filename_base_secure}.pdf"
        new_path = os.path.join(app.config['UPLOAD_FOLDER'], new_filename_pdf)

        try:
            reader = PdfReader(temp_path)
            writer = PdfWriter()
            kept_count = 0
            for idx, page_obj in enumerate(reader.pages):
                if str(idx) not in delete_pages_str:
                    writer.add_page(page_obj); kept_count += 1

            if kept_count == 0:
                 return render_edit_error("Cannot save an empty PDF.")

            with open(new_path, 'wb') as f: writer.write(f)
            print(f"Saved edited PDF: {new_path}")
            _cleanup_temp_files(filename, secure_base_filename)
            return redirect(url_for('index'))

        except Exception as e:
            print(f"Error during PDF writing: {e}")
            return render_edit_error(f"Failed to save PDF: {e}")

    # --- GET Request (Display Editor) ---
    elif request.method == 'GET':
        print(f"Processing GET request for {filename}, performing analysis...")
        suggested_deletions = []
        page_image_urls = []
        os.makedirs(image_folder_abs, exist_ok=True)
        try:
            doc = fitz.open(temp_path)
            # Assuming 'analyze_page' exists and is imported correctly
            from analyse import analyze_page # Ensure import is here or global
            for page_num, page in enumerate(doc):
                image_filename = f"page_{page_num + 1}.png"
                image_path_abs = os.path.join(image_folder_abs, image_filename)
                image_path_rel = os.path.join(image_folder_rel, image_filename).replace("\\", "/")
                preview_generated = False
                try: # OCR analysis and high-dpi generation
                    pix_ocr = page.get_pixmap(dpi=150, alpha=False) # Adjusted DPI
                    image_bytes_ocr = pix_ocr.tobytes("png")
                    analysis_result = analyze_page(page, page_num, image_bytes_ocr)
                    if analysis_result == 'DELETE': suggested_deletions.append(page_num)
                except Exception as e: print(f"Error during analysis/pixmap for page {page_num+1}: {e}")

                if not os.path.exists(image_path_abs): # Generate preview only if needed
                    try:
                        preview_pixmap = page.get_pixmap(dpi=72, alpha=False)
                        preview_pixmap.save(image_path_abs); preview_generated = True
                    except Exception as e: print(f"Error generating/saving preview image {image_path_abs}: {e}")
                else: preview_generated = True

                if preview_generated: page_image_urls.append(image_path_rel)
            doc.close()
        except Exception as e:
            print(f"Error processing PDF during GET {temp_path}: {e}")
            _cleanup_temp_files(filename, secure_base_filename)
            return redirect(url_for('index'))

        print(f"Rendering edit page for {filename}. Suggestions: {suggested_deletions}")
        try: page_image_urls.sort(key=lambda x: int(re.search(r'page_(\d+)\.png$', x).group(1)))
        except Exception: print("Warning: Could not sort page image URLs.")
        return render_template('edit_pdf.html', filename=filename, page_image_urls=page_image_urls,
                               suggested_deletions=suggested_deletions, form_data={})

@app.route('/cancel_edit/<path:filename>')
def cancel_edit(filename):
    """Cleans up temporary files for a cancelled edit operation."""
    if not filename or os.path.basename(filename) != filename:
        return redirect(url_for('index'))
    print(f"Cancel edit requested for: {filename}")
    secure_base_filename = secure_filename(os.path.splitext(filename)[0])
    _cleanup_temp_files(filename, secure_base_filename)
    return redirect(url_for('index'))

@app.route('/delete_processed_paper', methods=['POST'])
def delete_processed_paper():
    """Deletes a finalized paper from the UPLOAD_FOLDER."""
    filename_to_delete = request.form.get('filename_to_delete')
    if not filename_to_delete: return redirect(url_for('index'))
    secure_fname = secure_filename(filename_to_delete)
    if secure_fname != filename_to_delete: return redirect(url_for('index')) # Basic security check

    file_path = os.path.join(app.config['UPLOAD_FOLDER'], secure_fname)
    try:
        if os.path.isfile(file_path): # Ensure it's a file before deleting
            os.remove(file_path); print(f"Deleted: {secure_fname}")
        else: print(f"File not found for deletion: {file_path}")
    except OSError as e: print(f"Error deleting file {file_path}: {e}")
    return redirect(url_for('index'))

@app.route('/delete_paper', methods=['POST'])
def delete_paper():
    """Deletes a paper's metadata from DB and associated files/folders."""
    paper_id = request.form.get('paper_id')
    if not paper_id: return "No paper selected", 400
    db_conn = get_db()
    cursor = db_conn.cursor()
    cursor.execute("SELECT creator, subject, yr, task FROM papers WHERE paper_id = ?", (paper_id,))
    paper = cursor.fetchone()
    if not paper: return "Paper metadata not found", 404
    base_path = os.path.join(PAPERS_DIR, f"{paper['creator']}-{paper['subject']}-{paper['yr']}-{paper['task']}")
    cursor.execute("DELETE FROM responses WHERE qn_id IN (SELECT qn_id FROM questions WHERE paper_id = ?)", (paper_id,))
    cursor.execute("DELETE FROM question_notes WHERE qn_id IN (SELECT qn_id FROM questions WHERE paper_id = ?)", (paper_id,))
    cursor.execute("DELETE FROM questions WHERE paper_id = ?", (paper_id,))
    cursor.execute("DELETE FROM papers WHERE paper_id = ?", (paper_id,))
    db_conn.commit() 
    try:
        if os.path.exists(base_path) and os.path.isdir(base_path):
            shutil.rmtree(base_path)
            print(f"Deleted folder: {base_path}")
    except Exception as e:
        print(f"Error deleting folder {base_path}: {e}")
    return redirect(url_for('index'))

@app.route('/process_papers', methods=['GET'])
def process_papers():
    """Processes all PDFs in the UPLOAD_FOLDER."""
    from main import extract_questions_with_classification, process_answers_with_classification
    start_number = 21 if request.args.get('skip') == 'true' else 1
    scanned = request.args.get('scanned') == 'true'
    process_answers = request.args.get('answers') == 'true'
    upload_folder = app.config['UPLOAD_FOLDER']
    processed_count = 0
    print(f"Starting paper processing: Scanned={scanned}, Answers={process_answers}, SkipMCQ={start_number>1}")
    for filename in os.listdir(upload_folder):
        if allowed_file(filename): # Use allowed_file check
            file_base_name = filename.rsplit('.', 1)[0]
            pdf_path = os.path.join(upload_folder, filename)
            output_folder = os.path.join(PAPERS_DIR, file_base_name)
            print(f"Processing: {filename} -> {output_folder}")
            try:
                if process_answers:
                    process_answers_with_classification(pdf_path=pdf_path, output_folder=output_folder,
                                                        dpi=350, scanned=scanned, start_number=start_number)
                else:
                    extract_questions_with_classification(pdf_path=pdf_path, output_folder=output_folder,
                                                        csv_path=CLASSIFIER_CSV, db_path=DATABASE,
                                                        dpi=350, scanned=scanned)
                processed_count += 1
            except Exception as e:
                print(f"ERROR processing {filename}: {e}")
    print(f"Finished processing {processed_count} papers.")
    return redirect(url_for('browse_questions'))

@app.route('/browse_questions', methods=['GET'])
def browse_questions():
    """
    Displays filterable and searchable questions with pagination.
    This version supports both boolean operators ('and', 'or') and
    exact phrase searching using single quotes (e.g., '8 marks').
    """
    # --- Filters, pagination setup, db connection (No changes here) ---
    module_filter = request.args.get('module','')
    paper_filter = request.args.get('paper','')
    search_query = request.args.get('search', '').strip()
    short_answer_param = request.args.get('short_answer','')
    short_answer_filter = short_answer_param is not None and short_answer_param.lower() == 'true'
    page = request.args.get('page', 1, type=int)
    per_page = 10
    offset = (page - 1) * per_page
    db_conn = get_db()
    cursor = db_conn.cursor()
    cursor.execute("SELECT DISTINCT creator, yr, task, subject FROM papers ORDER BY creator, subject, yr, task")
    papers = cursor.fetchall()
    base_query = "SELECT q.qn_id FROM questions q JOIN papers p ON q.paper_id = p.paper_id"
    conditions, params = [], []
    if module_filter:
        module_list = module_filter.split(',')
        conditions.append(f"q.module || '.' || q.iq IN ({','.join('?'*len(module_list))})")
        params.extend(module_list)
    if paper_filter:
        paper_list = paper_filter.split(',')
        conditions.append(f"p.creator || '-' || p.subject || '-' || p.yr || '-' || p.task IN ({','.join('?'*len(paper_list))})")
        params.extend(paper_list)
    if short_answer_filter: conditions.append("q.question_no > 20")

    where_clause = ""
    if conditions:
        where_clause = " WHERE " + " AND ".join(conditions)

    cursor.execute(base_query + where_clause, params)
    all_matching_ids = [row['qn_id'] for row in cursor.fetchall()]
    filtered_ids = all_matching_ids

    # --- UNIFIED SEARCH LOGIC ---
    if search_query:
        print(f"Applying unified search: '{search_query}'")
        
        # This regex robustly tokenizes the query into words or quoted phrases
        tokens = re.findall(r"'[^']+'|\S+", search_query.lower())
        has_operators = 'and' in tokens or 'or' in tokens
        
        temp_filtered = []
        question_info_map = {}
        if all_matching_ids:
            ids_placeholder = ','.join('?' * len(all_matching_ids))
            cursor.execute(f"""
                SELECT q.qn_id, p.creator, p.subject, p.yr, p.task, q.question_no
                FROM questions q JOIN papers p ON q.paper_id = p.paper_id
                WHERE q.qn_id IN ({ids_placeholder})
            """, tuple(all_matching_ids))
            question_info_map = {row['qn_id']: dict(row) for row in cursor.fetchall()}

        for qn_id in all_matching_ids:
            q_info = question_info_map.get(qn_id)
            if not q_info: continue
            paths = get_question_paths(q_info['creator'], q_info['subject'], q_info['yr'], q_info['task'], q_info['question_no'])
            txt_path = paths.get("fs_txt_path")
            if not txt_path or not os.path.exists(txt_path):
                continue
            
            try:
                with open(txt_path, "r", encoding="utf-8") as txt_file:
                    question_text = txt_file.read().lower()
                    
                    def _check_match(term, text):
                        """Helper function to check for a word or a phrase."""
                        if term.startswith("'") and term.endswith("'"):
                            return term[1:-1] in text  # Check for phrase
                        return term in text  # Check for word

                    matches = False
                    if has_operators:
                        if not tokens: continue
                        first_term_index = 0
                        while first_term_index < len(tokens) and tokens[first_term_index] in ['and', 'or']:
                            first_term_index += 1
                        if first_term_index >= len(tokens): continue # Query was only operators
                        current_match = _check_match(tokens[first_term_index], question_text)
                        idx = first_term_index + 1
                        while idx < len(tokens) - 1:
                            operator = tokens[idx]
                            next_term = tokens[idx + 1]
                            if operator in ['and', 'or']:
                                next_term_match = _check_match(next_term, question_text)
                                if operator == "and":
                                    current_match = current_match and next_term_match
                                elif operator == "or":
                                    current_match = current_match or next_term_match
                                idx += 2 
                            else: 
                                current_match = current_match and _check_match(operator, question_text)
                                idx += 1 # Move to next token
                        matches = current_match

                    else:
                        # Logic for queries WITHOUT operators (implicit AND for all terms)
                        if tokens:
                           matches = all(_check_match(term, question_text) for term in tokens)

                    if matches:
                        temp_filtered.append(qn_id)

            except Exception as e:
                print(f"Search Error reading or processing {txt_path}: {e}")
        
        filtered_ids = temp_filtered # Update the list of IDs based on search

    # --- Pagination and Rendering (No changes here) ---
    total_results = len(filtered_ids)
    total_pages = math.ceil(total_results / per_page) if per_page > 0 else 1
    ids_for_page = filtered_ids[offset : offset + per_page]
    paginated_questions = [get_question_details(qn_id) for qn_id in ids_for_page if get_question_details(qn_id) is not None]

    return render_template(
        'browse_questions.html',
        questions=paginated_questions, papers=papers, short_answer_filter=short_answer_filter,
        page=page, total_pages=total_pages, module_filter=module_filter,
        paper_filter=paper_filter, search_query=search_query
    )


# In main.py

@app.route('/questions/<int:id>')
def questions(id):
    """
    Displays a single question with details, response form, and notes.
    Fetches question details and local notes from the local SQLite DB.
    """
    db_conn = get_db() # Get the local SQLite DB connection
    cursor = db_conn.cursor()
    question = get_question_details(id)
    if not question:
        print(f"Question details not found for qn_id {id}")
        return "Question not found", 404
    question_notes_dict = {}
    try:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS question_notes (
                qn_id INTEGER PRIMARY KEY,
                tips TEXT,
                mistakes TEXT,
                FOREIGN KEY (qn_id) REFERENCES questions(qn_id) ON DELETE CASCADE
            )
        """)
        cursor.execute("SELECT tips, mistakes FROM question_notes WHERE qn_id = ?", (id,))
        notes_row = cursor.fetchone()

        if notes_row:
            question_notes_dict[id] = dict(notes_row)

    except Exception as e:
        print(f"Error fetching local notes for qn_id {id}: {e}")


    # --- 3. Render Template ---
    # Pass the fetched question details AND the notes dictionary to the template.
    return render_template(
        'questions.html',
        item=id, # Keep passing item if template uses it, but question.qn_id is the same
        question=question, # Contains all question details + response
        question_notes_dict=question_notes_dict
    )

# In app.py

# NEW ASYNCHRONOUS ROUTE
@app.route('/get_ai_feedback_async', methods=['POST'])
def get_ai_feedback_async():
    """
    Handles an asynchronous request for AI feedback.
    Returns feedback or an error as a JSON object.
    """
    data = request.get_json()
    qn_id = data.get('qn_id')
    student_response = data.get('response')

    if not qn_id or not student_response:
        return jsonify({'error': 'Missing question ID or response.'}), 400

    question_text_info = get_question_details(qn_id)
    if not question_text_info:
        return jsonify({'error': 'Question details not found.'}), 404

    if not GEMINI_API_KEY:
        return jsonify({'error': 'AI feedback is not configured. Set GEMINI_API_KEY in your environment.'}), 503

    try:
        import google.generativeai as genai
    except ImportError:
        return jsonify({'error': 'AI feedback requires the optional google-generativeai package.'}), 503

    try:
        genai.configure(api_key=GEMINI_API_KEY)
        model = genai.GenerativeModel(GEMINI_MODEL)
        prompt = f"""
        Evaluate the student's response to the following question. Provide constructive feedback in Markdown format, including a score, an analysis of errors, and an exemplar answer at a Band 6 HSC level.

        Question: {question_text_info.get('txt_content', 'No question text available.')}

        Student Response: {student_response}
        """
        response = model.generate_content(prompt)
        # Check if the response has text content
        if response.text:
            return jsonify({'feedback': response.text})
        else:
            # Handle cases where the API returns a response with no text (e.g., safety blocks)
            return jsonify({'error': 'The AI model returned an empty response. This might be due to a content safety filter.'}), 500

    except Exception as e:
        print(f"Error calling Gemini API: {e}")
        return jsonify({'error': 'An error occurred while contacting the AI service.'}), 500


@app.route('/random_question', methods=['GET', 'POST'])
def random_question():
    """Displays a random question based on session filters."""
    if request.method == 'POST':
        module_filter_str = request.form.get('module_filter', '')
        session['module_filter'] = [item for item in module_filter_str.split(',') if item] 
        session['short_answer_filter'] = 'short_answer' in request.form
        session['mcq_only'] = 'mcq_only' in request.form
        session['has_answer'] = 'has_answer' in request.form
        session.modified = True 
        return redirect(url_for('random_question'))

    # --- GET Request Logic ---
    module_filter = session.get('module_filter', [])
    short_answer_filter = session.get('short_answer_filter', False)
    mcq_only = session.get('mcq_only', False)
    has_answer = session.get('has_answer', False)
    db_conn = get_db()
    cursor = db_conn.cursor()
    base_query = "SELECT q.qn_id FROM questions q JOIN papers p ON q.paper_id = p.paper_id" # Join needed if filtering on paper attrs
    conditions = []
    params = []
    if module_filter:
        conditions.append(f"q.module || '.' || q.iq IN ({','.join('?'*len(module_filter))})")
        params.extend(module_filter)
    if short_answer_filter: conditions.append("q.question_no > 20")
    if mcq_only: conditions.append("q.question_no <= 20")
    where_clause = ""
    if conditions: where_clause = " WHERE " + " AND ".join(conditions)
    cursor.execute(base_query + where_clause, params)
    question_ids = [row['qn_id'] for row in cursor.fetchall()]
    filtered_question_ids = []
    if has_answer:
        print("Filtering for questions with answer images...")
        question_info_map = {}
        if question_ids:
            ids_placeholder = ','.join('?' * len(question_ids))
            cursor.execute(f"""
                SELECT q.qn_id, p.creator, p.subject, p.yr, p.task, q.question_no
                FROM questions q JOIN papers p ON q.paper_id = p.paper_id
                WHERE q.qn_id IN ({ids_placeholder})
            """, tuple(question_ids))
            question_info_map = {row['qn_id']: dict(row) for row in cursor.fetchall()}

        for qn_id in question_ids:
            q_info = question_info_map.get(qn_id)
            if q_info:
                paths = get_question_paths(q_info['creator'], q_info['subject'], q_info['yr'], q_info['task'], q_info['question_no'])
                answer_image_fs_path = paths.get("fs_answer_im_path")
                if answer_image_fs_path and os.path.exists(answer_image_fs_path):
                    filtered_question_ids.append(qn_id)
    else:
        filtered_question_ids = question_ids
        print("Not filtering for answer images.")
    question_count = len(filtered_question_ids)
    print(f"Total questions after filtering: {question_count}")
    selected_question = None
    if filtered_question_ids:
        try:
            random_id = random.choice(filtered_question_ids)
            print(f"Selected random qn_id: {random_id}")
            selected_question = get_question_details(random_id)
            if not selected_question:
                print(f"Warning: get_question_details returned None for randomly selected ID {random_id}")
        except IndexError:
             print("Error: No question IDs left after filtering to choose from.")
        except Exception as e:
             print(f"Error selecting or getting details for random question: {e}")


    return render_template(
        'random_question.html', question=selected_question, module_filter=module_filter,
        short_answer_filter=short_answer_filter, mcq_only=mcq_only,
        has_answer=has_answer, question_count=question_count
    )

@app.route('/submit_response', methods=['POST'])
def submit_response():
    qn_id = request.form.get('qn_id')
    response_text = request.form.get('response')
    if not qn_id or not response_text:
        print("Submit response missing qn_id or response text")
        return redirect(url_for('random_question')) 

    db_conn = get_db()
    cursor = db_conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS responses (
            response_id INTEGER PRIMARY KEY AUTOINCREMENT,
            qn_id INTEGER, response TEXT, submitted_at TEXT,
            FOREIGN KEY (qn_id) REFERENCES questions (qn_id) ON DELETE CASCADE
        )""")
    now_iso = datetime.now().isoformat() 
    try:
        cursor.execute("INSERT INTO responses (qn_id, response, submitted_at) VALUES (?, ?, ?)",
                       (qn_id, response_text, now_iso))
        db_conn.commit()
        print(f"Response saved for qn_id {qn_id}")
    except sqlite3.Error as e:
        db_conn.rollback() 
        print(f"Error saving response for qn_id {qn_id}: {e}")
        return redirect(url_for('random_question')) 
    return redirect(url_for('random_question'))

@app.route('/responses', methods=['GET'])
def view_responses():
    """
    Displays responses, fetches teacher feedback from Firebase, and merges it.
    Also fetches local question notes.
    Groups responses by question for version navigation.
    """
    db_conn = get_db() # Local SQLite DB connection
    cursor = db_conn.cursor()

    # 1. Fetch all responses, ordered by qn_id and then by submission time (latest first)
    cursor.execute("""
        SELECT response_id, qn_id, response, submitted_at
        FROM responses
        ORDER BY qn_id, submitted_at DESC
    """)
    all_responses_flat = [dict(row) for row in cursor.fetchall()]

    # 2. Group responses by qn_id
    grouped_responses_by_qn = {}
    for resp_row in all_responses_flat:
        qn_id = resp_row['qn_id']
        if qn_id not in grouped_responses_by_qn:
            grouped_responses_by_qn[qn_id] = []
        grouped_responses_by_qn[qn_id].append(resp_row)

    # 3. Prepare the main list for the template.
    responses_page_data_intermediate = [] # Holds groups before final sorting
    unique_qn_ids_with_responses = list(grouped_responses_by_qn.keys())

    questions_dict_meta = {} # Cache for question metadata
    question_notes_dict_local = {} # Cache for local notes

    if unique_qn_ids_with_responses:
        # Fetch question details for all unique qn_ids efficiently
        for qn_id_val in unique_qn_ids_with_responses:
            # get_question_details fetches metadata; response/has_response fields will be overridden later
            details = get_question_details(qn_id_val) # This uses the LATEST response for question.response
            if details:
                questions_dict_meta[qn_id_val] = details
            else:
                print(f"Warning: Question details not found in local DB for qn_id {qn_id_val}")

        # Fetch notes for all relevant qn_ids
        try:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS question_notes (
                    qn_id INTEGER PRIMARY KEY, tips TEXT, mistakes TEXT,
                    FOREIGN KEY (qn_id) REFERENCES questions(qn_id) ON DELETE CASCADE
                )""")
            ids_placeholder = ','.join('?' * len(unique_qn_ids_with_responses))
            cursor.execute(f"SELECT qn_id, tips, mistakes FROM question_notes WHERE qn_id IN ({ids_placeholder})", tuple(unique_qn_ids_with_responses))
            notes_results = cursor.fetchall()
            question_notes_dict_local = {row['qn_id']: dict(row) for row in notes_results}
        except sqlite3.Error as e:
            print(f"SQLite error fetching notes: {e}")

        # Fetch and merge Firebase feedback (if applicable)
        if firestore_db is not None and questions_dict_meta:
            # print(f"Attempting to fetch feedback from Firebase Firestore for student {STUDENT_ID}...")
            firebase_feedback_map = get_feedback_from_firebase(STUDENT_ID)
            # print(f"Fetched {len(firebase_feedback_map)} feedback items from Firebase.")
            for qn_id_val, question_details_val in questions_dict_meta.items():
                if qn_id_val in firebase_feedback_map:
                    feedback_data = firebase_feedback_map[qn_id_val]
                    # Ensure 'teacherComment' key is added/updated in the question_details_val dictionary
                    questions_dict_meta[qn_id_val]['teacherComment'] = feedback_data.get('teacherComment', '')
                    # print(f"  Merged Firebase feedback into local data for qn_id {qn_id_val}")

    # 4. Construct the final data structure for the template
    for qn_id_val in unique_qn_ids_with_responses:
        question_meta = questions_dict_meta.get(qn_id_val)
        if question_meta: # Only proceed if we have metadata for the question
            question_responses_versions = grouped_responses_by_qn[qn_id_val] # Already sorted (latest first)
            
            responses_page_data_intermediate.append({
                'question_meta': question_meta, # This now includes 'teacherComment' if fetched
                'responses_versions': question_responses_versions, # List of response dicts for this qn
                'notes': question_notes_dict_local.get(qn_id_val, {}) # Notes for this qn
            })

    # 5. Sort the entire page data by the timestamp of the newest response for each question group
    # This ensures questions with the most recent activity appear first.
    responses_page_data_final = sorted(
        responses_page_data_intermediate,
        key=lambda x: x['responses_versions'][0]['submitted_at'] if x['responses_versions'] else '', # Safely access first response
        reverse=True
    )

    return render_template(
        'responses.html',
        responses_data=responses_page_data_final # The new structured data
    )
@app.route('/delete_question', methods=['POST'])
def delete_question():
    """
    Permanently deletes a question, its associated files (images, OCR),
    and its related database entries. Redirects to the random question page
    if the request originated there, otherwise defaults to the browse page.
    """
    qn_id = request.form.get('qn_id', type=int)
    
    # Determine the redirect target early, based on the page the user was on.
    referrer = request.referrer
    if referrer and url_for('random_question') in referrer:
        redirect_url = url_for('random_question')
    else:
        redirect_url = url_for('browse_questions')

    if not qn_id:
        print("Delete failed: Missing qn_id.")
        return redirect(redirect_url)

    print(f"Attempting to delete question with qn_id: {qn_id}")
    
    db_conn = get_db()
    cursor = db_conn.cursor()

    # Step 1: Get question details to find file paths before deleting the record
    cursor.execute("""
        SELECT q.question_no, p.creator, p.subject, p.yr, p.task
        FROM questions q JOIN papers p ON q.paper_id = p.paper_id
        WHERE q.qn_id = ?
    """, (qn_id,))
    question_info = cursor.fetchone()

    if not question_info:
        print(f"Delete failed: Question with qn_id {qn_id} not found in database.")
        return redirect(redirect_url)

    # Step 2: Delete associated files from the filesystem
    try:
        paths = get_question_paths(
            question_info['creator'],
            question_info['subject'],
            question_info['yr'],
            question_info['task'],
            question_info['question_no']
        )
        files_to_delete = [
            paths.get("fs_im_path"),
            paths.get("fs_txt_path"),
            paths.get("fs_answer_im_path"),
            paths.get("fs_answer_txt_path")
        ]

        for file_path in files_to_delete:
            if file_path and os.path.exists(file_path):
                os.remove(file_path)
                print(f"  - Deleted file: {file_path}")

    except Exception as e:
        print(f"Error during file deletion for qn_id {qn_id}: {e}")

    # Step 3: Delete the question from the database
    try:
        cursor.execute("DELETE FROM questions WHERE qn_id = ?", (qn_id,))
        db_conn.commit()
        print(f"Successfully deleted question {qn_id} and associated records from the database.")
    except sqlite3.Error as e:
        db_conn.rollback()
        print(f"Database error during question deletion for qn_id {qn_id}: {e}")
    
    # Step 4: Redirect to the determined URL
    print(f"Redirecting to {redirect_url} after delete operation.")
    return redirect(redirect_url)
@app.route('/update_response', methods=['POST'])
def update_response():
    """Updates the text of an existing response."""
    response_id = request.form.get('response_id')
    updated_text = request.form.get('updated_response')
    if not response_id or updated_text is None: 
        return "Missing response ID or updated text", 400

    db_conn = get_db()
    cursor = db_conn.cursor()
    cursor.execute("UPDATE responses SET response = ? WHERE response_id = ?", (updated_text, response_id))
    db_conn.commit()
    return redirect(url_for('view_responses'))

@app.route('/save_notes', methods=['POST'])
def save_notes():
    """
    Saves or updates tips and mistakes notes for a question in the LOCAL SQLite DB.
    Also updates the module/iq classification in the LOCAL SQLite DB.
    """
    qn_id = request.form.get('qn_id', type=int) 
    tips = request.form.get('tips', '').strip()
    mistakes = request.form.get('mistakes', '').strip()
    module_iq = request.form.get('module_iq') 
    if qn_id is None:
        print("save_notes: Missing qn_id.")
        return "Missing data (qn_id)", 400

    db_conn = get_db() 
    cursor = db_conn.cursor()

    if module_iq: 
        try:
            parts = module_iq.split('.')
            if len(parts) == 2:
                new_module = int(parts[0]) 
                new_iq = int(parts[1])     
                cursor.execute("UPDATE questions SET module = ?, iq = ? WHERE qn_id = ?", (new_module, new_iq, qn_id))
            else:
                print(f"save_notes: Invalid module.iq format provided: {module_iq}")
        except ValueError:
            print(f"save_notes: Invalid integer value in module.iq: {module_iq}")
            pass 
        except Exception as e:
            print(f"Error updating local question module/iq for qn_id {qn_id}: {e}")
            pass 

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS question_notes (
            qn_id INTEGER PRIMARY KEY,
            tips TEXT,
            mistakes TEXT,
            FOREIGN KEY (qn_id) REFERENCES questions(qn_id) ON DELETE CASCADE
        )
    """)
    cursor.execute("""
        INSERT INTO question_notes (qn_id, tips, mistakes) VALUES (?, ?, ?)
        ON CONFLICT(qn_id) DO UPDATE SET tips = excluded.tips, mistakes = excluded.mistakes
    """, (qn_id, tips, mistakes))

    db_conn.commit() 
    # Determine redirect target based on referrer or a sensible default
    referrer = request.referrer
    if referrer and url_for('browse_questions') in referrer:
        return redirect(referrer) # Go back to browse if notes saved from there
    elif referrer and url_for('questions', id=qn_id) in referrer:
        return redirect(url_for('questions', id=qn_id)) # Go back to specific question page
    else:
        return redirect(url_for('view_responses')) # Default to responses page

@app.route('/clear_processing_queue', methods=['POST'])
def clear_processing_queue():
    """Deletes all files from the processing queue folder (UPLOAD_FOLDER)."""
    upload_folder = app.config['UPLOAD_FOLDER']
    cleared_count = 0
    try:
        for filename in os.listdir(upload_folder):
            file_path = os.path.join(upload_folder, filename)
            if os.path.isfile(file_path):
                os.remove(file_path)
                cleared_count += 1
    except Exception as e:
        print(f"Error while clearing processing queue: {e}")    
    return redirect(url_for('index'))

@app.route('/question_count', methods=['GET'])
def question_count():
    """Calculates the number of questions matching given filters."""
    module_filter_str = request.args.get('module_filter') 
    short_answer_filter = request.args.get('short_answer') == 'on' 
    mcq_only = request.args.get('mcq_only') == 'on'
    has_answer = request.args.get('has_answer') == 'on'
    module_filter = module_filter_str.split(',') if module_filter_str else []
    print(f"Calculating count for filters: module={module_filter}, short={short_answer_filter}, mcq={mcq_only}, answer={has_answer}") 
    try:
        db_conn = get_db()
        cursor = db_conn.cursor()
        base_query = "SELECT q.qn_id FROM questions q JOIN papers p ON q.paper_id = p.paper_id"
        conditions = []
        params = []
        if module_filter:
            conditions.append(f"q.module || '.' || q.iq IN ({','.join('?'*len(module_filter))})")
            params.extend(module_filter)
        if short_answer_filter: conditions.append("q.question_no > 20")
        if mcq_only: conditions.append("q.question_no <= 20")
        where_clause = ""
        if conditions: where_clause = " WHERE " + " AND ".join(conditions)
        cursor.execute(base_query + where_clause, params)
        question_ids = [row['qn_id'] for row in cursor.fetchall()]
        if has_answer:
            question_info_map = {}
            if question_ids:
                ids_placeholder = ','.join('?' * len(question_ids))
                cursor.execute(f"""
                    SELECT q.qn_id, p.creator, p.subject, p.yr, p.task, q.question_no
                    FROM questions q JOIN papers p ON q.paper_id = p.paper_id
                    WHERE q.qn_id IN ({ids_placeholder})
                """, tuple(question_ids))
                question_info_map = {row['qn_id']: dict(row) for row in cursor.fetchall()}
            final_count = 0
            for qn_id in question_ids:
                 q_info = question_info_map.get(qn_id)
                 if q_info:
                     paths = get_question_paths(q_info['creator'], q_info['subject'], q_info['yr'], q_info['task'], q_info['question_no'])
                     answer_image_fs_path = paths.get("fs_answer_im_path")
                     if answer_image_fs_path and os.path.exists(answer_image_fs_path):
                         final_count += 1
        else:
            final_count = len(question_ids)
        print(f"Calculated count: {final_count}")
        return str(final_count)
    except Exception as e:
        print(f"Error calculating question count: {e}")
        return "Error", 500

@app.route('/static/<path:path>')
def send_static(path):
    return send_from_directory('static', path)

@app.route('/papers/<path:path>')
def send_paper_file(path):
    if '..' in path or path.startswith('/'):
        return "Invalid path", 400
    return send_from_directory(PAPERS_DIR, path)
@app.route('/delete_response_version/<int:response_id>', methods=['POST'])
def delete_response_version(response_id):
    """Deletes a specific version of a response from the database."""
    if request.method == 'POST':
        try:
            db_conn = get_db()
            cursor = db_conn.cursor()
            cursor.execute("DELETE FROM responses WHERE response_id = ?", (response_id,))
            db_conn.commit()
            print(f"Response version (ID: {response_id}) deleted successfully.")
        except sqlite3.Error as e:
            print(f"Error deleting response version (ID: {response_id}): {e}")
        except Exception as e:
            print(f"Unexpected error deleting response version (ID: {response_id}): {e}")
        return redirect(url_for('view_responses'))
    return redirect(url_for('view_responses'))
@app.route('/update_question_ocr', methods=['POST'])
def update_question_ocr():
    """
    Updates the OCR text content for a specific question by writing to its file.
    """
    qn_id = request.form.get('qn_id', type=int) 
    updated_ocr_text = request.form.get('updated_ocr_text')
    if qn_id is None or updated_ocr_text is None:
        print("update_question_ocr: Missing qn_id or updated_ocr_text")
        return redirect(url_for('browse_questions')) 
    print(f"Attempting to update OCR text for qn_id: {qn_id}")
    question_details = get_question_details(qn_id)
    if not question_details:
        print(f"update_question_ocr: Question details not found for qn_id {qn_id}")
        return redirect(url_for('browse_questions')) 
    paths = get_question_paths(
        question_details.get('creator'),
        question_details.get('subject'),
        question_details.get('yr'),
        question_details.get('task'),
        question_details.get('question_no')
    )
    fs_txt_path = paths.get("fs_txt_path")
    if not fs_txt_path:
        print(f"update_question_ocr: File path could not be determined for qn_id {qn_id}")
        return redirect(url_for('questions', id=qn_id)) 
    txt_dir = os.path.dirname(fs_txt_path)
    if not os.path.exists(txt_dir):
         print(f"Warning: Directory for OCR file does not exist: {txt_dir}. Attempting to create.")
         try:
             os.makedirs(txt_dir, exist_ok=True)
         except OSError as e:
             print(f"Error creating directory {txt_dir}: {e}")
             return redirect(url_for('questions', id=qn_id)) 
    try:
        with open(fs_txt_path, 'w', encoding='utf-8') as f:
            f.write(updated_ocr_text)
        print(f"Successfully updated OCR text file: {fs_txt_path}")
    except Exception as e:
        print(f"Error writing updated OCR text to file {fs_txt_path}: {e}")
    return redirect(url_for('questions', id=qn_id))
# In app.py, add these two new routes anywhere.
# Make sure you have `import random` and `from flask import session, redirect` at the top of your file.
# In app.py
# Make sure you have 'from datetime import datetime' at the top of your file.

@app.route('/practice_setup', methods=['GET', 'POST'])
def practice_setup():
    """
    Handles the setup of a new practice set.
    POST: Gathers questions, SORTS them by question number, stores them in the session,
          and records the start time for the timer.
    """
    if request.method == 'POST':
        # 1. Get user configuration from form
        try:
            num_questions = int(request.form.get('num_questions', 10))
            time_limit_minutes = int(request.form.get('time_limit', 20))
        except (ValueError, TypeError):
            return "Invalid number format for questions or time limit.", 400
            
        module_filter_str = request.form.get('module_filter', '')
        module_filter = [item for item in module_filter_str.split(',') if item]
        mcq_only = 'mcq_only' in request.form
        short_answer = 'short_answer' in request.form

        # 2. Build and execute DB query to find matching questions
        db_conn = get_db()
        cursor = db_conn.cursor()
        # Fetch question_no as well for sorting
        base_query = "SELECT q.qn_id, q.question_no FROM questions q"
        conditions = []
        params = []

        if module_filter:
            conditions.append(f"q.module || '.' || q.iq IN ({','.join('?'*len(module_filter))})")
            params.extend(module_filter)
        if mcq_only:
            conditions.append("q.question_no <= 20")
        if short_answer:
            conditions.append("q.question_no > 20")
        
        if conditions:
            base_query += " WHERE " + " AND ".join(conditions)
        
        cursor.execute(base_query, params)
        all_matching_questions = [dict(row) for row in cursor.fetchall()]

        if not all_matching_questions:
            return "No questions found matching your criteria. Please adjust your filters.", 404

        # 3. Prepare the question list: Shuffle, slice, THEN sort.
        random.shuffle(all_matching_questions)
        selected_questions = all_matching_questions[:num_questions]
        
        # Sort the selected subset by question number for progressive difficulty
        selected_questions.sort(key=lambda x: x['question_no'])
        
        final_question_ids = [q['qn_id'] for q in selected_questions]

        # 4. Store practice set details in the user's session
        session['practice_set'] = {
            'question_ids': final_question_ids,
            'total_questions': len(final_question_ids),
            'time_limit_seconds': time_limit_minutes * 60,
            'start_time': datetime.now().timestamp(), # Record the precise start time
            'current_question_index': 0,
            'user_answers': {}
        }
        session.modified = True

        return redirect(url_for('practice_view'))

    # For a GET request, just render the setup page
    return render_template('practice_setup.html')


@app.route('/practice_view', methods=['GET', 'POST'])
def practice_view():
    """
    Handles the active practice session with a persistent timer.
    """
    if 'practice_set' not in session or 'start_time' not in session['practice_set']:
        return redirect(url_for('practice_setup'))
    
    practice_data = session['practice_set']
    
    # --- Timer Calculation ---
    elapsed_time = datetime.now().timestamp() - practice_data.get('start_time', 0)
    time_remaining_seconds = max(0, int(practice_data['time_limit_seconds'] - elapsed_time))

    if request.method == 'POST':
        # Save response
        qn_id = request.form.get('qn_id')
        response = request.form.get('response', '')
        if qn_id:
            practice_data['user_answers'][qn_id] = response
        
        # Determine navigation
        direction = request.form.get('direction', 'next')
        current_index = practice_data.get('current_question_index', 0)
        
        if direction == 'next':
            current_index += 1
        elif direction == 'previous':
            current_index -= 1
        
        # Finish if time is up, user clicks finish, or it's the last question
        if time_remaining_seconds <= 0 or direction == 'finish' or current_index >= practice_data['total_questions']:
            session['practice_set'] = practice_data
            session.modified = True
            return redirect(url_for('practice_results'))
            
        practice_data['current_question_index'] = max(0, current_index)
        session['practice_set'] = practice_data
        session.modified = True
        
        return redirect(url_for('practice_view'))

    # --- GET Request Logic ---
    current_index = practice_data.get('current_question_index', 0)
    question_ids = practice_data.get('question_ids', [])
    
    if current_index >= len(question_ids):
        return redirect(url_for('practice_results'))

    current_qn_id = str(question_ids[current_index])
    question_details = get_question_details(int(current_qn_id))

    # Format remaining time for display
    minutes = time_remaining_seconds // 60
    seconds = time_remaining_seconds % 60
    time_limit_formatted = f"{str(minutes).zfill(2)}:{str(seconds).zfill(2)}"

    return render_template(
        'practice_view.html',
        question=question_details,
        current_question_num=current_index + 1,
        total_questions=practice_data['total_questions'],
        time_remaining_seconds=time_remaining_seconds, # Pass calculated remaining time
        time_limit_formatted=time_limit_formatted,
        saved_answer=practice_data['user_answers'].get(current_qn_id),
        is_last_question=(current_index == practice_data['total_questions'] - 1)
    )

@app.route('/practice_results')
def practice_results():
    """
    Gathers data for the practice set review page.
    This includes the user's answers and the model answers for self-assessment.
    """
    if 'practice_set' not in session:
        return redirect(url_for('practice_setup'))
    
    practice_data = session.get('practice_set', {})
    question_ids = practice_data.get('question_ids', [])
    user_answers = practice_data.get('user_answers', {})
    
    if not question_ids:
        return redirect(url_for('practice_setup'))
        
    results = []
    
    for qn_id_str in question_ids:
        qn_id = int(qn_id_str)
        # get_question_details already fetches the question, its notes, and its model answer info.
        question_details = get_question_details(qn_id)
        if not question_details:
            continue
        
        user_answer = user_answers.get(str(qn_id))
            
        results.append({
            'question': question_details,
            'user_answer': user_answer,
            # The 'notes' are already part of the question_details dictionary now
            'notes': {
                'tips': question_details.get('tips'),
                'mistakes': question_details.get('mistakes')
            }
        })
        
    total_questions = len(question_ids)
    answered_count = len([ans for ans in user_answers.values() if ans])
    
    # Clear the session so the user can start a new practice set cleanly
    session.pop('practice_set', None)
    
    return render_template(
        'practice_results.html',
        results=results,
        total_questions=total_questions,
        answered_count=answered_count
    )
if __name__ == '__main__':
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "7000")),
        debug=os.environ.get("FLASK_DEBUG", "0") == "1",
    )