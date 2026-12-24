# -*- coding: utf-8 -*-
import os
import re
import numpy as np
import sqlite3
import glob
from collections import defaultdict
from sklearn.feature_extraction.text import TfidfVectorizer, ENGLISH_STOP_WORDS
from sklearn.metrics.pairwise import cosine_similarity
from tqdm import tqdm 

# --- Configuration ---
PAPERS_BASE_DIR = "papers"
IQ_TEXTS_FOLDER = "iq_texts"
DB_PATH = "main.db"
TOP_K_KEYWORDS = 5 # Number of top contributing tokens to use as keywords
RECLASSIFY_THRESHOLD = 5 # **NEW**: Only reclassify questions with fewer than this many keywords.

# --- Text Cleaning (No changes) ---
CUSTOM_STOP_WORDS = list(ENGLISH_STOP_WORDS) + [
    'figure', 'figures', 'diagram', 'diagrams', 'graph', 'graphs', 'table', 'tables',
    'question', 'mark', 'marks', 'total', 'booklet', 'page', 'section', 'attempt',
    'option', 'options', 'select', 'choose', 'correct', 'answer', 'answers',
    'january', 'february', 'march', 'april', 'may', 'june', 'july', 'august',
    'september', 'october', 'november', 'december'
]

def clean_text(text):
    """Cleans text: lowercase, remove non-alpha, short words, stop words."""
    if not isinstance(text, str): return ""
    text = text.lower()
    text = re.sub(r"<.*?>", " ", text)
    text = re.sub(r"[^a-z\s]", " ", text)
    text = re.sub(r"\b[a-z]{1,2}\b", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    words = text.split()
    return " ".join([word for word in words if word not in CUSTOM_STOP_WORDS])

# --- Classifier Setup (No changes) ---
def load_iq_data(iq_list, folder_path):
    """Loads IQ definition texts."""
    texts, labels = [], []
    print(f"Loading IQ definition texts from: {folder_path}")
    for iq in tqdm(iq_list, desc="Loading IQ Definitions"):
        filename = f"{iq[0]}.{iq[1]}.txt"
        path = os.path.join(folder_path, filename)
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f: texts.append(f.read())
                labels.append(f"{iq[0]}_{iq[1]}")
            except Exception as e: print(f"Error reading {path}: {e}")
        else: print(f"Warning: Missing IQ definition file: {path}")
    print(f"Loaded {len(texts)} IQ definitions.")
    return texts, labels

def word_distribution_scores(text, n_blocks=5):
    """Calculates word distribution score across text blocks."""
    words = clean_text(text).split()
    if not words: return {}
    block_size = max(1, len(words) // n_blocks)
    blocks = [words[i*block_size:(i+1)*block_size] for i in range(n_blocks)]
    if n_blocks * block_size < len(words): blocks[-1].extend(words[n_blocks*block_size:])
    word_blocks = defaultdict(set)
    for i, block in enumerate(blocks): [word_blocks[w].add(i) for w in set(block)]
    return {word: len(b) / n_blocks for word, b in word_blocks.items()}

def setup_classifier(iq_pairs, iq_texts_folder):
    """Loads data, trains vectorizer, creates maps."""
    print("Setting up classifier...")
    docs, labels = load_iq_data(iq_pairs, iq_texts_folder)
    if not docs: return print("Error: No IQ definitions loaded.") or (None,)*4
    distribution_maps = {label: word_distribution_scores(text) for text, label in zip(docs, labels)}
    cleaned_docs = [clean_text(doc) for doc in docs]
    vectorizer = TfidfVectorizer(ngram_range=(1, 2), min_df=1, sublinear_tf=True, smooth_idf=True)
    try:
        X = vectorizer.fit_transform(cleaned_docs)
        if X.shape[1] == 0: raise ValueError("Vocabulary is empty after processing.")
    except ValueError as e: return print(f"Error vectorizing: {e}") or (None,)*4
    iq_vectors = dict(zip(labels, X))
    print("Classifier setup complete.")
    return vectorizer, iq_vectors, distribution_maps, labels

# --- Prediction Function (No changes) ---
def predict_best_iq(question_text, vectorizer, iq_vectors, distribution_maps, labels, boost_weight=0.5):
    """Predicts the best IQ label and top contributing tokens based on boosted similarity."""
    if not (clean_q := clean_text(question_text)): return None
    try: q_vec = vectorizer.transform([clean_q])
    except ValueError: return None
    question_tokens = set(clean_q.split())
    if not question_tokens: return None
    feature_names = np.array(vectorizer.get_feature_names_out())
    results = []
    for label in labels:
        if label not in iq_vectors: continue
        doc_vec = iq_vectors[label]
        dist_map = distribution_maps.get(label, {})
        raw_sim = cosine_similarity(q_vec, doc_vec)[0][0]
        boost = sum(dist_map.get(w, 0) for w in question_tokens if w in dist_map) / len(question_tokens)
        boosted_sim = raw_sim + boost_weight * boost
        q_indices = q_vec.nonzero()[1]
        token_contributions = []
        for idx in q_indices:
            if idx < doc_vec.shape[1]:
                token = feature_names[idx]
                contrib = q_vec[0, idx] * doc_vec[0, idx]
                if contrib > 1e-6: token_contributions.append((token, contrib))
        results.append({
            "label": label,
            "boosted_sim": boosted_sim,
            "top_tokens": sorted(token_contributions, key=lambda x: abs(x[1]), reverse=True)
        })
    return max(results, key=lambda x: x["boosted_sim"]) if results else None

# --- Database Interaction ---
def get_paper_id(cursor, creator, yr, task, subject):
    """Fetches paper_id."""
    try:
        cursor.execute("SELECT paper_id FROM papers WHERE creator=? AND yr=? AND task=? AND subject=?", (creator, yr, task, subject))
        return res[0] if (res := cursor.fetchone()) else None
    except sqlite3.Error as e: print(f"DB error fetching paper_id: {e}"); return None
    
# *** NEW FUNCTION ***
def get_question_keywords(cursor, paper_id, q_num):
    """Fetches the existing keywords for a question from the database."""
    try:
        cursor.execute("SELECT keywords FROM questions WHERE paper_id=? AND question_no=?", (paper_id, q_num))
        result = cursor.fetchone()
        return result[0] if result else None
    except sqlite3.Error as e:
        print(f"DB error fetching keywords for Q{q_num} P{paper_id}: {e}")
        return None

def update_question_classification(cursor, paper_id, q_num, module, iq, keywords_str):
    """Updates a question's classification."""
    try:
        cursor.execute("UPDATE questions SET module=?, iq=?, keywords=? WHERE paper_id=? AND question_no=?", (module, iq, keywords_str, paper_id, q_num))
        return cursor.rowcount
    except sqlite3.Error as e: print(f"DB error updating Q{q_num} P{paper_id}: {e}"); return 0

# --- Filename Parsing (No changes) ---
def parse_foldername(foldername):
    """Parses folder name 'CREATOR-SUBJECT-YEAR-TASK'."""
    parts = foldername.split("-")
    details = {"creator": "Unknown", "subject": "Unknown", "yr": "Unknown", "task": foldername}
    if len(parts) >= 4: details = {"creator": parts[0], "subject": parts[1], "yr": parts[2], "task": "-".join(parts[3:])}
    elif len(parts) == 3: details = {"creator": parts[0], "subject": parts[1], "yr": parts[2], "task": "Unknown"}
    return details

# --- Main Re-classification Loop (MODIFIED) ---
def reclassify_and_update():
    """Main function to reclassify questions with few keywords and update the database."""
    iq_pairs = [(m,n) for m in [5,6,7,8] for n in range(1, 6 if m in [5,8] else (4 if m==6 else 5))]

    vectorizer, iq_vectors, distribution_maps, iq_labels = setup_classifier(iq_pairs, IQ_TEXTS_FOLDER)
    if not vectorizer: return print("Classifier setup failed. Exiting.")

    try: conn = sqlite3.connect(DB_PATH); cursor = conn.cursor()
    except sqlite3.Error as e: return print(f"Fatal DB connect error '{DB_PATH}': {e}")

    print(f"\nStarting re-classification for questions with < {RECLASSIFY_THRESHOLD} keywords...")
    processed_papers, updated_questions, skipped_questions = 0, 0, 0
    paper_folders = [d for d in os.listdir(PAPERS_BASE_DIR) if os.path.isdir(os.path.join(PAPERS_BASE_DIR, d))]

    for foldername in tqdm(paper_folders, desc="Processing Papers"):
        paper_folder_path = os.path.join(PAPERS_BASE_DIR, foldername)
        paper_details = parse_foldername(foldername)
        paper_id = get_paper_id(cursor, **paper_details)

        if paper_id is None: tqdm.write(f"  Paper {foldername} not in DB. Skipping."); continue
        processed_papers += 1

        question_files = glob.glob(os.path.join(paper_folder_path, "question_*.txt"))
        if not question_files: continue

        paper_updates = 0
        for txt_filepath in tqdm(question_files, desc=f"Questions in {foldername}", leave=False):
            if not (match := re.search(r"question_(\d+)\.txt$", os.path.basename(txt_filepath))): continue
            q_num = int(match.group(1))

            # *** MODIFIED LOGIC: CHECK KEYWORD COUNT BEFORE PROCESSING ***
            existing_keywords = get_question_keywords(cursor, paper_id, q_num)
            
            # Count the keywords. Handle None (no entry) or empty string.
            keyword_count = len(existing_keywords.split(',')) if existing_keywords and existing_keywords.strip() else 0
            
            if keyword_count >= RECLASSIFY_THRESHOLD:
                skipped_questions += 1
                continue # Skip this question as it already has enough keywords

            # --- Proceed with re-classification only if threshold is not met ---
            try:
                with open(txt_filepath, "r", encoding="utf-8") as f: question_text = f.read()
            except Exception as e: tqdm.write(f" Error reading {txt_filepath}: {e}"); continue

            prediction = predict_best_iq(question_text, vectorizer, iq_vectors, distribution_maps, iq_labels)

            if prediction:
                try:
                    module, iq = map(int, prediction['label'].split('_'))
                    keywords = [token for token, _ in prediction['top_tokens'][:TOP_K_KEYWORDS]]
                    rows = update_question_classification(cursor, paper_id, q_num, module, iq, ", ".join(keywords))
                    if rows > 0: paper_updates += 1
                except Exception as e: tqdm.write(f" Error processing/updating Q{q_num} P{paper_id}: {e}")

        if paper_updates > 0:
            conn.commit()
            updated_questions += paper_updates
            tqdm.write(f"  Committed {paper_updates} updates for paper {foldername}.")

    conn.close()
    print(f"\n--- Re-classification Finished ---")
    print(f"Processed {processed_papers} papers found in DB.")
    print(f"Total questions skipped (already had >= {RECLASSIFY_THRESHOLD} keywords): {skipped_questions}")
    print(f"Total questions updated: {updated_questions}")

# --- Run the Process (No changes) ---
if __name__ == "__main__":
    if not all(os.path.exists(p) for p in [PAPERS_BASE_DIR, IQ_TEXTS_FOLDER, DB_PATH]):
        print(f"Error: One or more required paths not found: "
              f"Papers='{PAPERS_BASE_DIR}', IQ Texts='{IQ_TEXTS_FOLDER}', DB='{DB_PATH}'")
    else:
        reclassify_and_update()