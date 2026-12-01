import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


class ExportTests(unittest.TestCase):
    def test_read_only_lexical_allowlist(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / 'fixture.sqlite'
            with sqlite3.connect(database) as connection:
                connection.executescript("""
                    CREATE TABLE words(id,text,normalized_text);
                    CREATE TABLE entries(word_id,part_of_speech,definition);
                    CREATE TABLE vocabulary_books(id,title);
                    CREATE TABLE book_words(book_id,normalized_text,sequence_index);
                    CREATE TABLE users(secret);
                    INSERT INTO words VALUES('w','apple','apple');
                    INSERT INTO entries VALUES('w','noun','protected text');
                    INSERT INTO vocabulary_books VALUES('b','Book');
                    INSERT INTO book_words VALUES('b','apple',1);
                    INSERT INTO users VALUES('private fixture');
                """)
            connection.close()
            original = database.read_bytes()
            script = Path(__file__).resolve().parents[2] / 'export_dictionary_manifest.py'
            subprocess.run([sys.executable, str(script), str(database), str(root / 'export')], check=True, capture_output=True)
            self.assertEqual(database.read_bytes(), original)
            text = ''.join(p.read_text(encoding='utf-8') for p in (root / 'export').iterdir())
            self.assertNotIn('protected text', text)
            self.assertNotIn('private fixture', text)
            report = json.loads((root / 'export' / 'export-report.json').read_text())
            self.assertEqual(report['words'], 1)
            self.assertEqual(report['missing_book_words'], [])
