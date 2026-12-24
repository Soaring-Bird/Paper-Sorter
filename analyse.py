try:
    import pymupdf as fitz  # PyMuPDF >= 1.24 preferred module name
except ImportError:  # Older PyMuPDF releases
    import fitz
import numpy as np
import re
import pytesseract
from PIL import Image
import io

OCR_LOW_CHAR_THRESHOLD = 100     # Below this, likely blank or lines
LOW_BLOCK_THRESHOLD = 10      # Few blocks might indicate Title or Blank/Lines
LARGE_TEXT_HEIGHT_RATIO = 0.05 # Block height > 8% of page height suggests Title font
HIGH_DRAWING_THRESHOLD = 10   # Many drawing paths (ambiguous: lines or diagram?)
HIGH_WHITESPACE_RATIO = 0.75 # Very high whitespace suggests blank
TITLE_INSTR_KEYWORDS = ['instructions','reading time','mapping grid', 'student id', 'extra writing space', 'marking guidelines', 'calculator','criteria']
QUESTION_KEYWORDS = ['why', 'what', 'diagram', 'table', 'graph', 'how', 'explain', 'describe', 'evaluate', 'assess'] # Keep keywords

def analyze_page(page, page_num, image_bytes):
    """
    Analyzes a PDF page using Pytesseract OCR and suggests deletion.
    Prioritizes Title/Instruction keywords for deletion.
    Args:
        page: PyMuPDF page object.
        page_num: 0-based page index.
        image_bytes: Bytes of the page rendered as an image (e.g., PNG).
    Returns: 'KEEP' or 'DELETE'
    """
    page_rect = page.rect
    page_area = page_rect.width * page_rect.height
    if page_area == 0: return 'DELETE'

    ocr_text = ""
    total_chars = 0
    try:
        pil_image = Image.open(io.BytesIO(image_bytes))
        ocr_text = pytesseract.image_to_string(pil_image, lang='eng', config='--psm 3')
        total_chars = len(ocr_text.strip())
    except pytesseract.TesseractNotFoundError:
        print(f"Page {page_num+1}: Tesseract not found. Cannot perform OCR analysis. Defaulting to KEEP.")
        return 'KEEP'
    except Exception as e:
        print(f"Error during OCR for page {page_num+1}: {e}")
        # Continue, total_chars will be 0
    whitespace_ratio = 0
    try:
        temp_img = Image.open(io.BytesIO(image_bytes)).convert('L')
        img_array = np.array(temp_img)
        if img_array.size > 0:
             white_pixels = np.sum(img_array > 240)
             whitespace_ratio = white_pixels / img_array.size
    except Exception as e:
        print(f"Warning: Could not calculate whitespace for page {page_num+1}: {e}")

    # --- Get Drawing/Image Counts ---
    num_drawings = len(page.get_drawings())
    num_images = len(page.get_images())

    # --- Keyword Analysis (on OCR text) ---
    text_content_lower = ocr_text.lower()
    has_question_keywords = any(keyword in text_content_lower for keyword in QUESTION_KEYWORDS)
    has_question_pattern = bool(re.search(r'(^|\s)(q|question)\s*\d+|^\s*\d+\s*[.)]|\(\s*[a-z]\s*\)', text_content_lower, re.MULTILINE | re.IGNORECASE))
    has_title_keywords = any(keyword in text_content_lower for keyword in TITLE_INSTR_KEYWORDS)

    # --- Decision Logic ---
 

    # >>> RULE 0: Prioritize Title/Instruction Keywords <<<
    # If any title/instruction keyword is present, DELETE immediately.
    if has_title_keywords:
        print(f"Page {page_num+1}: DELETE (Priority Title/Instruction Keyword Found in OCR) {[keyword in text_content_lower for keyword in TITLE_INSTR_KEYWORDS]}")
        return 'DELETE'

    # Rule 1: Blank Page (High whitespace AND very low OCR text)
    # Check specific phrase too, though 'page intentionally left blank' is in TITLE_INSTR_KEYWORDS now.
    if whitespace_ratio > HIGH_WHITESPACE_RATIO and total_chars < OCR_LOW_CHAR_THRESHOLD:
        print(f"Page {page_num+1}: DELETE (Blank - WS: {whitespace_ratio:.2f}, OCR Chars: {total_chars})")
        return 'DELETE'

    # Rule 2: (Original Title Rule is removed/covered by Rule 0)
    # Optional: Rule for very low OCR text without specific keywords (might be sparse title/instructions missed by keywords)
    if not has_question_keywords and not has_question_pattern and total_chars < OCR_LOW_CHAR_THRESHOLD and total_chars > 5: # Avoid truly blank pages
         print(f"Page {page_num+1}: DELETE (Suspected Title/Instr - Very Low OCR Chars: {total_chars})")
         return 'DELETE'

    # Rule 3: Writing Lines Page (Extremely low OCR text, few drawings/images)
    if total_chars < OCR_LOW_CHAR_THRESHOLD  and num_drawings < 10 and num_images == 0:
        print(f"Page {page_num+1}: DELETE (Suspected Lines - Very Low OCR: {total_chars}, Drawings: {num_drawings})")
        return 'DELETE'

    # Rule 4: Question Page (Keywords/Pattern in OCR OR sufficient OCR text)
    if (has_question_keywords or has_question_pattern) and total_chars > OCR_LOW_CHAR_THRESHOLD:
        print(f"Page {page_num+1}: KEEP (Question Keyword/Pattern in OCR, Chars: {total_chars})")
        return 'KEEP'

    # Rule 5: Image heavy page (Keep if PyMuPDF detects images)
    # Place this *before* the default keep, as diagrams might have low OCR text
    if num_images > 3:
         print(f"Page {page_num+1}: KEEP (Contains Images Detected by PyMuPDF)")
         return 'KEEP'
    # --- Default Case ---
    # Only reached if no delete rules matched and no specific keep rules matched
    print(f"Page {page_num+1}: KEEP (Default/Uncertain - OCR Chars:{total_chars}, WS:{whitespace_ratio:.2f}, Draw:{num_drawings}, Img:{num_images})")
    return 'KEEP'