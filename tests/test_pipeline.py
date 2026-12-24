import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from main import (  # noqa: E402
    classify_question,
    filter_question_markers,
    load_keyword_rules,
    parse_filename,
    save_to_db,
    setup_db,
)


class PipelineUnitTests(unittest.TestCase):
    def test_parse_filename_full(self):
        self.assertEqual(
            parse_filename("ABC-BIO-2024-Trials.pdf"),
            {"creator": "ABC", "subject": "BIO", "yr": "2024", "task": "Trials"},
        )

    def test_parse_filename_with_hyphenated_task(self):
        self.assertEqual(
            parse_filename("ABC-BIO-2024-AT1-Task.pdf"),
            {"creator": "ABC", "subject": "BIO", "yr": "2024", "task": "AT1-Task"},
        )

    def test_parse_filename_short(self):
        self.assertEqual(
            parse_filename("paper.pdf"),
            {"creator": "paper", "subject": "Unknown", "yr": "Unknown", "task": "Unknown"},
        )

    def test_filter_markers_sequence_and_proximity(self):
        markers = [
            {"number": 2024, "page": 0, "y_pos": 10, "marker_text": "2024", "text_start": 0},
            {"number": 1, "page": 0, "y_pos": 100, "marker_text": "1.", "text_start": 10},
            {"number": 1, "page": 0, "y_pos": 110, "marker_text": "1.", "text_start": 20},
            {"number": 3, "page": 0, "y_pos": 300, "marker_text": "3.", "text_start": 50},
            {"number": 50, "page": 0, "y_pos": 400, "marker_text": "50.", "text_start": 80},
            {"number": 4, "page": 1, "y_pos": 50, "marker_text": "4.", "text_start": 0},
        ]
        accepted = filter_question_markers(markers, start_num=1)
        self.assertEqual([m["number"] for m in accepted], [1, 3, 4])

    def test_classify_question_best_overlap(self):
        rules = [
            (5, 1, ["dna", "mitosis", "cell"]),
            (5, 2, ["dna", "protein"]),
            (6, 1, ["enzyme"]),
        ]
        match, keywords = classify_question("Explain the role of DNA and protein synthesis.", rules)
        self.assertEqual(match, (5, 2))
        self.assertEqual(sorted(keywords), ["dna", "protein"])

    def test_classify_question_no_match(self):
        self.assertEqual(classify_question("Nothing relevant here.", [(5, 1, ["dna"])]), (None, []))

    def test_load_keyword_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "rules.csv")
            with open(path, "w", encoding="utf-8") as f:
                f.write("5,1,DNA, Mitosis ,,Cell\nbad,row\n6,2,Enzyme\n")
            rules = load_keyword_rules(path)
        self.assertEqual(
            rules,
            [(5, 1, ["dna", "mitosis", "cell"]), (6, 2, ["enzyme"])],
        )

    def test_load_keyword_rules_missing_file(self):
        self.assertEqual(load_keyword_rules("/does/not/exist.csv"), [])

    def test_schema_and_save_to_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "test.db")
            setup_db(db_path)
            paper = {"creator": "ABC", "subject": "BIO", "yr": "2024", "task": "Trials"}
            save_to_db(
                db_path,
                paper,
                [
                    {"question_no": 1, "module": 5, "iq": 1, "keywords": "dna"},
                    {"question_no": 2, "module": None, "iq": None, "keywords": ""},
                ],
            )
            # Re-saving updates in place rather than duplicating rows.
            save_to_db(
                db_path,
                paper,
                [{"question_no": 1, "module": 5, "iq": 2, "keywords": "mitosis"}],
            )
            import sqlite3

            with sqlite3.connect(db_path) as conn:
                papers = conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
                questions = conn.execute(
                    "SELECT question_no, module, iq, keywords FROM questions ORDER BY question_no"
                ).fetchall()
            self.assertEqual(papers, 1)
            self.assertEqual(
                questions,
                [(1, 5, 2, "mitosis"), (2, None, None, "")],
            )


if __name__ == "__main__":
    unittest.main()
