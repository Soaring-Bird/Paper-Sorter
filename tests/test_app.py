import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class AppBootTests(unittest.TestCase):
    def test_empty_db_routes(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            os.environ.update(
                {
                    "PAPER_SORTER_DB": os.path.join(tmp, "main.db"),
                    "PAPER_SORTER_PAPERS_DIR": os.path.join(tmp, "papers"),
                    "PAPER_SORTER_UPLOAD_DIR": os.path.join(tmp, "paper_dump"),
                    "PAPER_SORTER_TEMP_DIR": os.path.join(tmp, "temp"),
                    "FLASK_SECRET_KEY": "test-key",
                }
            )
            sys.modules.pop("app", None)
            import app as app_module

            client = app_module.app.test_client()
            for path in ["/", "/browse_questions", "/random_question", "/responses", "/practice_setup"]:
                response = client.get(path)
                self.assertEqual(response.status_code, 200, path)
            self.assertEqual(client.get("/papers/missing.png").status_code, 404)
            self.assertEqual(client.get("/edit_pdf?filename=../main.db").status_code, 302)


if __name__ == "__main__":
    unittest.main()
