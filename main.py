"""PDF ingestion pipeline for Paper Sorter.

Renders PDF pages with PyMuPDF, OCRs them with Tesseract, locates question
markers, crops each question into an image + text pair, optionally classifies
it against a keyword CSV, and stores the metadata in SQLite.
"""

import csv
import io
import os
import re
import sqlite3

import cv2
import numpy as np
try:
    import pymupdf as fitz  # PyMuPDF >= 1.24 preferred module name
except ImportError:  # Older PyMuPDF releases
    import fitz
import pytesseract
from operator import itemgetter
from PIL import Image


def render_pdf_to_images(pdf_path, dpi=400, scanned=False):
    pdf_document = fitz.open(pdf_path)
    page_images = []
    for page_number in range(len(pdf_document)):
        pix = pdf_document[page_number].get_pixmap(dpi=dpi)
        img = Image.open(io.BytesIO(pix.tobytes("png")))
        img = img.convert("L")
        if scanned:
            open_cv_image = np.array(img)
            if open_cv_image.dtype != np.uint8:
                open_cv_image = cv2.convertScaleAbs(open_cv_image)
            open_cv_image = cv2.GaussianBlur(open_cv_image, (5, 5), 0)  # Reduce noise
            open_cv_image = cv2.adaptiveThreshold(
                open_cv_image, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2
            )
            img = Image.fromarray(open_cv_image)
        page_images.append(img)
    pdf_document.close()
    return page_images


def get_y_pos_for_number_robust(ocr_data, num_str):
    """Finds the minimum Y-position of a word token matching the number string."""
    texts = ocr_data.get("text", [])
    tops = ocr_data.get("top", [])
    levels = ocr_data.get("level", [])
    if not (texts and len(texts) == len(tops) == len(levels)):
        return 0
    target_pattern = re.compile(r"^" + re.escape(num_str) + r"\b", re.IGNORECASE)
    min_y = float("inf")
    found = False
    for i in range(len(texts)):
        word = texts[i].strip()
        y_pos = tops[i]
        if target_pattern.match(word):
            min_y = min(min_y, y_pos)
            found = True
    return min_y if found else 0


def ocr_and_find_markers(image, page_num, patterns):
    """Performs OCR and finds potential question markers with Y-positions."""
    if image is None:
        return "", {}, []
    config = r"--oem 1 --psm 6"
    markers, ocr_data, text = [], {}, ""
    try:
        ocr_data = pytesseract.image_to_data(
            image, lang="eng", config=config, output_type=pytesseract.Output.DICT
        )
        text = pytesseract.image_to_string(image, lang="eng", config=config)
        candidate_markers_in_text = []
        for pattern in patterns:
            for match in pattern.finditer(text):
                try:
                    q_num = int(match.group(1))
                    candidate_markers_in_text.append(
                        {
                            "number": q_num,
                            "text_start": match.start(),
                            "marker_text": match.group(0).strip(),
                        }
                    )
                except (ValueError, IndexError):
                    continue

        candidate_markers_in_text.sort(key=itemgetter("text_start"))
        processed_numbers_on_page = set()
        for candidate in candidate_markers_in_text:
            q_num = candidate["number"]
            if q_num in processed_numbers_on_page:
                continue
            processed_numbers_on_page.add(q_num)
            y_pos = get_y_pos_for_number_robust(ocr_data, str(q_num))

            if y_pos > 0:
                markers.append(
                    {
                        "number": q_num,
                        "page": page_num,
                        "y_pos": y_pos,
                        "text_start": candidate["text_start"],
                        "marker_text": candidate["marker_text"],
                    }
                )
    except Exception as e:
        print(f"Error OCR/find P{page_num}: {e}")

    markers.sort(key=itemgetter("y_pos"))
    return text, ocr_data, markers


def filter_question_markers(markers, start_num=1):
    """Filters markers based on a monotonically increasing sequence and vertical proximity."""
    if not markers:
        return []
    sorted_markers = sorted(markers, key=itemgetter("page", "y_pos"))

    accepted = []
    last_q_num = start_num - 1
    min_yr, max_yr = 1900, 2050
    vertical_proximity_threshold = 20
    MAX_JUMP = 15

    print("Filtering potential markers...")
    for m in sorted_markers:
        q_num = m["number"]
        current_page = m["page"]

        # Rule 1: Skip if it looks like a year
        marker_text_cleaned = re.sub(r"[\s.]", "", m["marker_text"])
        is_numeric_only_marker = marker_text_cleaned.isdigit() or (
            marker_text_cleaned[:-1].isdigit() and marker_text_cleaned.endswith(".")
        )
        if min_yr <= q_num <= max_yr and is_numeric_only_marker:
            print(f"  - Skipping Q{q_num} on P{current_page} - looks like a year ({m['marker_text']}).")
            continue

        # Rule 2: Proximity check against the last accepted marker on the same page
        if accepted and accepted[-1]["page"] == current_page:
            y_diff = m["y_pos"] - accepted[-1]["y_position"]
            if y_diff < vertical_proximity_threshold:
                print(
                    f"  - Skipping Q{q_num} on P{current_page} - too close ({y_diff}px) to "
                    f"previous accepted marker Q{accepted[-1]['number']}."
                )
                continue

        # Rule 3: Sequence check
        is_first_expected = q_num == start_num and not accepted
        is_valid_sequence_step = (q_num > last_q_num) and (q_num - last_q_num <= MAX_JUMP)

        if is_first_expected or is_valid_sequence_step:
            accepted.append(
                {
                    "number": q_num,
                    "page": current_page,
                    "y_position": m["y_pos"],
                    "text_start": m["text_start"],
                }
            )
            last_q_num = q_num
            print(f"  + Accepted Q{q_num} on P{current_page}. Last accepted is now {last_q_num}.")
        else:
            print(
                f"  - Skipping Q{q_num} on P{current_page} - does not follow sequence "
                f"(last_q_num={last_q_num})."
            )

    print(f"\nAccepted {len(accepted)} questions: {[q['number'] for q in accepted]}\n")
    return accepted


def remove_white_blocks(image):
    np_image = np.array(image.convert("L"))
    new_image_rows, contiguous_block = [], []
    for row in np_image:
        if np.any(row < 245):
            if contiguous_block:
                new_image_rows.extend([np.full(row.shape, 255, dtype=np.uint8)] * 20)
                contiguous_block = []
            new_image_rows.append(row)
        else:
            contiguous_block.append(row)
    if contiguous_block:
        new_image_rows.extend([np.full(row.shape, 255, dtype=np.uint8)] * 20)
    if not new_image_rows:
        return Image.new("L", (image.width, 1), 255)
    return Image.fromarray(np.array(new_image_rows))


def crop_and_combine(start_p, end_p, cur_q, next_q, images, texts, padding_px=10):
    """Crops, pads, and combines image/text segments for a question."""
    comb_arr = None
    q_text = ""
    offset_top = 15
    offset_bot = 10

    for p_idx in range(start_p, end_p + 1):
        if p_idx < 0 or p_idx >= len(images) or images[p_idx] is None:
            continue

        img = images[p_idx]
        page_text = texts[p_idx]
        w, h = img.size

        crop_y0 = max(0, cur_q["y_position"] - offset_top) if p_idx == start_p else 0
        nq_y = next_q.get("y_position", h + offset_bot) if next_q else h + offset_bot
        crop_y1 = h if p_idx != end_p else max(crop_y0 + 1, nq_y - offset_bot)
        crop_y1 = min(crop_y1, h)

        cropped_img = None
        if crop_y0 < crop_y1:
            try:
                cropped_img = img.crop((0, crop_y0, w, crop_y1))
            except Exception as e:
                print(f"Error cropping image for Q{cur_q['number']} P{p_idx}: {e}")

        processed_arr = None
        if cropped_img and cropped_img.height > 0 and cropped_img.width > 0:
            try:
                processed_img = remove_white_blocks(cropped_img)
                if processed_img and processed_img.height > 0:
                    if processed_img.mode != "L":
                        processed_img = processed_img.convert("L")
                    processed_arr = np.array(processed_img)
            except Exception as e:
                print(f"Error processing image array for Q{cur_q['number']} P{p_idx}: {e}")

        if processed_arr is not None and processed_arr.size > 0:
            if comb_arr is None:
                comb_arr = processed_arr
            else:
                h1, w1 = comb_arr.shape
                h2, w2 = processed_arr.shape
                target_w = max(w1, w2)
                if w1 < target_w:
                    comb_arr = np.pad(
                        comb_arr, ((0, 0), (0, target_w - w1)), "constant", constant_values=255
                    )
                if w2 < target_w:
                    processed_arr = np.pad(
                        processed_arr, ((0, 0), (0, target_w - w2)), "constant", constant_values=255
                    )
                padding_arr = np.full((padding_px, target_w), 255, dtype=np.uint8)
                comb_arr = np.vstack((comb_arr, padding_arr, processed_arr))

        t_start = cur_q.get("text_start", 0) if p_idx == start_p else 0
        nq_ts = next_q.get("text_start", len(page_text)) if next_q else len(page_text)
        t_end = len(page_text) if p_idx != end_p else nq_ts
        t_start = max(0, min(t_start, len(page_text)))
        t_end = max(t_start, min(t_end, len(page_text)))
        segment_text = page_text[t_start:t_end].strip()
        if segment_text:
            if q_text:
                q_text += "\n\n"
            q_text += segment_text

    final_img = Image.fromarray(comb_arr, "L") if comb_arr is not None and comb_arr.size > 0 else None
    q_text = re.sub(r"\n{3,}", "\n\n", q_text).strip()
    return final_img, q_text


def save_question_files(out_folder, q_num, text, image, prefix="question"):
    """Saves question (or answer) text and image."""
    try:
        os.makedirs(out_folder, exist_ok=True)
    except OSError as e:
        return print(f"Error creating dir {out_folder}: {e}")
    try:
        with open(os.path.join(out_folder, f"{prefix}_{q_num}.txt"), "w", encoding="utf-8") as f:
            f.write(text)
    except Exception as e:
        print(f"Error saving text {prefix} {q_num}: {e}")
    if image and image.height > 0 and image.width > 0:
        try:
            img = image if image.mode in ("L", "RGB") else image.convert("RGB")
            img.save(os.path.join(out_folder, f"{prefix}_{q_num}.png"))
        except Exception as e:
            print(f"Error saving image {prefix} {q_num}: {e}")


def load_keyword_rules(csv_path):
    """Loads classifier rules in 'module,iq,keyword1,keyword2,...' CSV format."""
    if not csv_path or not os.path.exists(csv_path):
        print(f"Warning: classifier rules not found at {csv_path!r}; questions will be saved unclassified.")
        return []
    rules = []
    with open(csv_path, mode="r", encoding="utf-8-sig", newline="") as csvfile:
        reader = csv.reader(csvfile)
        for row in reader:
            if len(row) < 3:
                continue
            try:
                module_number = int(row[0].strip())
                inquiry_question_number = int(row[1].strip())
            except ValueError:
                continue
            keywords = [word.strip().lower() for word in row[2:] if word.strip()]
            if keywords:
                rules.append((module_number, inquiry_question_number, keywords))
    return rules


def classify_question(question_text, rules):
    """Returns ((module, iq), matched_keywords) for the best keyword overlap."""
    question_words = re.findall(r"\b\w+\b", question_text.lower())
    question_text_cleaned = " ".join(question_words)
    padded_text = f" {question_text_cleaned} "
    max_overlap = 0
    best_match = None
    matched_keywords = []
    for module_number, inquiry_question_number, keywords in rules:
        overlap = []
        for keyword in keywords:
            if f" {keyword} " in padded_text:
                overlap.append(keyword)
        if len(overlap) > max_overlap:
            max_overlap = len(overlap)
            best_match = (module_number, inquiry_question_number)
            matched_keywords = overlap
    return best_match, matched_keywords


def setup_db(db_path):
    """Creates the database schema if it does not already exist."""
    schema_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")
    db_dir = os.path.dirname(os.path.abspath(db_path))
    if db_dir and not os.path.exists(db_dir):
        try:
            os.makedirs(db_dir)
        except OSError as e:
            print(f"Warn: Cannot create DB dir '{db_dir}': {e}")
    with sqlite3.connect(db_path) as conn:
        with open(schema_path, "r", encoding="utf-8") as schema_file:
            conn.executescript(schema_file.read())


def save_to_db(db_path, paper_details, q_details):
    """Saves paper and question details to SQLite, updating duplicates."""
    try:
        setup_db(db_path)
        with sqlite3.connect(db_path) as conn:
            conn.execute("PRAGMA foreign_keys = ON")
            cursor = conn.cursor()
            cursor.execute(
                "INSERT OR IGNORE INTO papers (creator, yr, task, subject) "
                "VALUES (:creator, :yr, :task, :subject)",
                paper_details,
            )
            cursor.execute(
                "SELECT paper_id FROM papers WHERE creator=:creator AND yr=:yr AND task=:task AND subject=:subject",
                paper_details,
            )
            paper_row = cursor.fetchone()
            if not paper_row:
                return

            paper_id = paper_row[0]
            rows = [
                (
                    paper_id,
                    q["question_no"],
                    q.get("module"),
                    q.get("iq"),
                    q.get("keywords"),
                )
                for q in q_details
            ]
            if rows:
                cursor.executemany(
                    """
                    INSERT INTO questions (paper_id, question_no, module, iq, keywords)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(paper_id, question_no) DO UPDATE SET
                        module = excluded.module,
                        iq = excluded.iq,
                        keywords = excluded.keywords
                    """,
                    rows,
                )
                conn.commit()
                print(f"Saved {len(rows)} questions for paper_id {paper_id}.")
    except sqlite3.Error as e:
        print(f"Database Error: {e}")


def parse_filename(filename):
    """Parses 'CREATOR-SUBJECT-YEAR-TASK.pdf' format."""
    parts = os.path.splitext(filename)[0].split("-")
    details = {
        "creator": "Unknown",
        "subject": "Unknown",
        "yr": "Unknown",
        "task": os.path.splitext(filename)[0],
    }
    if len(parts) >= 4:
        details = {
            "creator": parts[0],
            "subject": parts[1],
            "yr": parts[2],
            "task": "-".join(parts[3:]),
        }
    elif len(parts) == 3:
        details = {"creator": parts[0], "subject": parts[1], "yr": parts[2], "task": "Unknown"}
    elif len(parts) == 2:
        details = {"creator": parts[0], "subject": parts[1], "yr": "Unknown", "task": "Unknown"}
    elif len(parts) == 1:
        details = {"creator": parts[0], "subject": "Unknown", "yr": "Unknown", "task": "Unknown"}
    print(f"Parsed '{filename}' -> {details}")
    return details


def _question_patterns():
    return [
        re.compile(r"^\s*(?:Question|QUESTION)\s+(\d+)", re.MULTILINE | re.IGNORECASE),
        re.compile(r"^\s*Q\s*(\d+)\.?", re.MULTILINE | re.IGNORECASE),
        re.compile(r"^\s*(\d+)\.\s", re.MULTILINE),
        re.compile(r"^\s*(\d+)\s+[A-Z]", re.MULTILINE),
        re.compile(r"^\s*(\d+)\n", re.MULTILINE),
    ]


def _ocr_document(images, start_num):
    """OCR every page and return page texts plus filtered question markers."""
    patterns = _question_patterns()
    all_texts, all_markers = [], []
    for i, img in enumerate(images):
        print(f"  OCR Page {i + 1}/{len(images)}...")
        text, _, markers_on_page = ocr_and_find_markers(img, i, patterns)
        all_texts.append(text)
        all_markers.extend(markers_on_page)
    question_meta = filter_question_markers(all_markers, start_num)
    return all_texts, question_meta


def _append_end_marker(question_meta, images, all_texts):
    last_q_page = min(question_meta[-1]["page"], len(images) - 1)
    last_page_height = images[last_q_page].height if last_q_page >= 0 else 10000
    last_page_text_len = len(all_texts[last_q_page]) if 0 <= last_q_page < len(all_texts) else 0
    question_meta.append(
        {
            "number": -1,
            "page": last_q_page,
            "y_position": last_page_height + 1000,
            "text_start": last_page_text_len + 1000,
        }
    )
    return question_meta


def extract_questions_with_classification(pdf_path, output_folder, csv_path, db_path, dpi=350, scanned=False, start_q=1):
    """Extracts question images/text from a PDF and stores classified metadata in SQLite."""
    pdf_filename = os.path.basename(pdf_path)
    print(f"\n--- Processing: {pdf_filename} ---")
    try:
        os.makedirs(output_folder, exist_ok=True)
    except OSError as e:
        return print(f"Error creating output dir '{output_folder}': {e}")

    setup_db(db_path)
    paper_meta = parse_filename(pdf_filename)
    images = render_pdf_to_images(pdf_path, dpi, scanned)
    if not images:
        return print("No images rendered from PDF.")

    rules = load_keyword_rules(csv_path)
    all_texts, question_meta = _ocr_document(images, start_q)
    if not question_meta:
        return print("No valid questions found after filtering.")
    _append_end_marker(question_meta, images, all_texts)

    db_q_details = []
    for i in range(len(question_meta) - 1):
        curr_q = question_meta[i]
        next_q = question_meta[i + 1]
        q_num = curr_q["number"]
        print(f"Extracting Q{q_num}...")

        q_image, q_text = crop_and_combine(
            curr_q["page"], next_q["page"], curr_q, next_q, images, all_texts
        )
        if not q_text and (not q_image or q_image.height == 0):
            print(f"  - Warn: No content found for Q{q_num}. Skipping.")
            continue

        save_question_files(output_folder, q_num, q_text, q_image)
        classification, matched_keywords = classify_question(q_text, rules)
        module, iq = classification if classification else (None, None)
        db_q_details.append(
            {
                "question_no": q_num,
                "module": module,
                "iq": iq,
                "keywords": ", ".join(matched_keywords),
            }
        )

    if db_q_details:
        save_to_db(db_path, paper_meta, db_q_details)

    print(f"--- Finished: {pdf_filename} ---")


def process_answers_with_classification(pdf_path, output_folder, dpi=350, scanned=False, start_number=1):
    """Extracts answer images/text from a PDF into '<output_folder>/answer_N.*'."""
    pdf_filename = os.path.basename(pdf_path)
    print(f"\n--- Processing ANSWER sheet: {pdf_filename} ---")
    try:
        os.makedirs(output_folder, exist_ok=True)
    except OSError as e:
        return print(f"Error creating output dir '{output_folder}': {e}")

    images = render_pdf_to_images(pdf_path, dpi, scanned)
    if not images:
        return print("No images rendered from PDF.")

    all_texts, question_meta = _ocr_document(images, start_number)
    if not question_meta:
        return print("No valid answer markers found after filtering.")
    _append_end_marker(question_meta, images, all_texts)

    saved = 0
    for i in range(len(question_meta) - 1):
        curr_q = question_meta[i]
        next_q = question_meta[i + 1]
        q_num = curr_q["number"]
        answer_image, answer_text = crop_and_combine(
            curr_q["page"], next_q["page"], curr_q, next_q, images, all_texts
        )
        if not answer_text and (not answer_image or answer_image.height == 0):
            print(f"  - Warn: No content found for answer {q_num}. Skipping.")
            continue
        save_question_files(output_folder, q_num, answer_text, answer_image, prefix="answer")
        saved += 1

    print(f"--- Finished: {pdf_filename} ({saved} answers) ---")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Extract questions from a Paper Sorter PDF.")
    parser.add_argument("pdf", help="Path to a PDF named CREATOR-SUBJECT-YEAR-TASK.pdf")
    parser.add_argument("--output", help="Output folder (default: papers/<file stem>)")
    parser.add_argument("--csv", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "biology_keywords.csv"))
    parser.add_argument("--db", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.db"))
    parser.add_argument("--dpi", type=int, default=350)
    parser.add_argument("--scanned", action="store_true")
    parser.add_argument("--start", type=int, default=1)
    args = parser.parse_args()

    stem = os.path.splitext(os.path.basename(args.pdf))[0]
    output = args.output or os.path.join(os.path.dirname(os.path.abspath(__file__)), "papers", stem)
    extract_questions_with_classification(
        args.pdf, output, args.csv, args.db, dpi=args.dpi, scanned=args.scanned, start_q=args.start
    )
