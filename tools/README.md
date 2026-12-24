# Optional tools

Install `requirements-optional.txt` to use these scripts. Run them from the project root.

- `reclassify.py` — re-runs TF-IDF classification for questions with fewer than five stored keywords. Expects an `iq_texts/` folder containing `<module>.<iq>.txt` definition files and reads `papers/` + `main.db` (paths can be edited at the top of the script).
- `visualisations.py` — Dash dashboard over the `questions` and `papers` tables in `main.db`.
