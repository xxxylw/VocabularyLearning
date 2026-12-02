import importlib.util
import json
from pathlib import Path
from contextlib import closing
import sqlite3
import gzip
import tempfile
import unittest


class PackageTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).with_name('package_backup.py')
        self.assertTrue(path.exists(), 'package implementation missing')
        spec = importlib.util.spec_from_file_location('package_backup', path)
        self.package = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.package)
        self.words = [{'id': k, 'text': v, 'normalized_text': v} for k, v in [('defined', 'apple'), ('alias', 'apple-fragment-'), ('bad', 'nonsense-fragment')]]
        self.entry = {'word_id': 'defined', 'word': 'apple', 'senses': [{'part_of_speech': 'noun', 'definition': 'a round fruit with red or green skin', 'example': 'I ate an apple.'}], 'source': 'fusio_original_ai', 'review_status': 'unreviewed', 'provenance': {'provider': 'test', 'model': 'test', 'prompt_version': 'v1', 'generated_at': '2026-12-02T00:00:00Z'}}
        self.anomalies = [{'id': 'alias', 'reason': 'fragment'}, {'id': 'bad', 'reason': 'unknown source form'}]
        self.resolutions = [{'raw_word_id': 'alias', 'canonical_word_id': 'defined', 'status': 'resolved_alias', 'evidence': {'commit': 'abc', 'paths': ['source.json']}}]

    def test_raw_words_accounted_without_claiming_full_definitions(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = self.package.build(self.words, [self.entry], [], [], self.anomalies, self.resolutions, Path(tmp) / 'backup.sqlite', 'entries-checksum')
            self.assertFalse(report['complete'])
            self.assertTrue(report['eligible_complete'])
            self.assertEqual(report['source_accounted_words'], 3)
            self.assertEqual(report['resolved_alias_words'], 1)
            self.assertEqual(report['unresolved_quarantine_words'], 1)
            self.assertEqual(report['human_reviewed_words'], 0)
            self.assertFalse(report['human_review_complete'])
            self.assertEqual(set(report['missing_word_ids']), {'alias', 'bad'})
            with closing(sqlite3.connect(Path(tmp) / 'backup.sqlite')) as db:
                tables = {row[0] for row in db.execute("select name from sqlite_master where type='table'")}
                self.assertEqual(tables, {'words', 'entries', 'examples', 'books', 'book_memberships', 'headword_aliases', 'source_quarantine', 'build_metadata'})
                self.assertEqual(db.execute('select count(*) from words').fetchone()[0], 3)
                self.assertEqual(db.execute('pragma foreign_key_check').fetchall(), [])
                self.assertEqual(db.execute('pragma integrity_check').fetchone()[0], 'ok')
            self.assertEqual(report['entries_sha256'], 'entries-checksum')
            compressed = Path(tmp) / 'backup.sqlite.gz'
            checksum = self.package.compress_verified(Path(tmp) / 'backup.sqlite', compressed)
            self.assertEqual(checksum, self.package.digest(compressed))
            with gzip.open(compressed, 'rb') as stream:
                self.assertEqual(stream.read(), (Path(tmp) / 'backup.sqlite').read_bytes())

    def test_unknown_or_undefined_alias_target_rejected(self):
        for canonical in ['missing', 'bad']:
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(ValueError):
                    self.package.build(self.words, [self.entry], [], [], self.anomalies, [{**self.resolutions[0], 'canonical_word_id': canonical}], Path(tmp) / 'backup.sqlite', 'hash')

    def test_unaccounted_normal_missing_word_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                self.package.build(self.words, [self.entry], [], [], [], [], Path(tmp) / 'backup.sqlite', 'hash')


if __name__ == '__main__':
    unittest.main()
