import importlib.util
import tempfile
import sqlite3
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('runner', Path(__file__).with_name('runner.py'))


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(Path(__file__).with_name('runner.py').exists(), 'runner implementation missing')
        self.runner = importlib.util.module_from_spec(SPEC)
        SPEC.loader.exec_module(self.runner)
        self.words = [{'id': 'w1', 'text': 'apple', 'normalized_text': 'apple', 'parts_of_speech': ['noun']}]
        self.entry = {'word_id': 'w1', 'word': 'apple', 'senses': [{'part_of_speech': 'noun', 'definition': 'a round fruit with firm flesh and red or green skin', 'example': 'She ate an apple after lunch.'}], 'source': 'fusio_original_ai', 'review_status': 'unreviewed'}
        self.entry['provenance'] = {'provider': 'openai_codex_chatgpt', 'model': 'test', 'prompt_version': 'v1', 'generated_at': '2026-12-01T00:00:00Z'}

    def test_valid_content_is_complete_but_not_reviewed(self):
        report = self.runner.validate(self.words, [self.entry])
        self.assertTrue(report['complete'])
        self.assertEqual(report['human_reviewed_words'], 0)

    def test_missing_duplicate_and_unknown_ids_fail(self):
        for entries in [[], [self.entry, self.entry], [{**self.entry, 'word_id': 'foreign'}]]:
            self.assertFalse(self.runner.validate(self.words, entries)['complete'])

    def test_empty_sense_and_circular_definitions_fail(self):
        for senses in [[], [{'part_of_speech': 'noun', 'definition': 'an apple is a useful apple', 'example': 'An apple fell.'}], [{'part_of_speech': 'noun', 'definition': ' ', 'example': 'An apple fell.'}]]:
            self.assertFalse(self.runner.validate(self.words, [{**self.entry, 'senses': senses}])['complete'])

    def test_wrong_word_and_unapproved_source_fail(self):
        for entry in [{**self.entry, 'word': 'pear'}, {**self.entry, 'source': 'oxford_api'}]:
            self.assertFalse(self.runner.validate(self.words, [entry])['complete'])

    def test_missing_provenance_fails(self):
        entry = {k: v for k, v in self.entry.items() if k != 'provenance'}
        self.assertFalse(self.runner.validate(self.words, [entry])['complete'])

    def test_failed_batch_keeps_checkpoint_and_can_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'entries.jsonl'
            def fail(_):
                raise ValueError('bad batch')
            report = self.runner.generate(self.words, output, fail, 1, 1)
            self.assertFalse(report['complete'])
            self.assertEqual(report['generated_words'], 0)
            report = self.runner.generate(self.words, output, lambda _: [self.entry], 1, 1)
            self.assertTrue(report['complete'])
            report = self.runner.generate(self.words, output, fail, 1, 1)
            self.assertTrue(report['complete'])

    def test_sqlite_contains_content_only_with_independent_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'content.sqlite'
            self.runner.export_sqlite(self.words, [self.entry], [{'id': 'b1', 'title': 'Book'}], [{'book_id': 'b1', 'normalized_text': 'apple', 'sequence_index': 1}], output)
            with closing(sqlite3.connect(output)) as connection:
                tables = {r[0] for r in connection.execute("select name from sqlite_master where type='table'")}
                self.assertEqual(tables, {'words', 'entries', 'examples', 'books', 'book_memberships'})
                self.assertTrue(connection.execute('select id from entries').fetchone()[0].startswith('fusio-independent:'))
                self.assertEqual(connection.execute('pragma foreign_key_check').fetchall(), [])

    def test_stops_after_three_consecutive_failed_batches(self):
        words = [{**self.words[0], 'id': 'w' + str(i)} for i in range(5)]
        attempts = []
        def fail(batch):
            attempts.append(batch)
            raise ValueError('provider unavailable')
        with tempfile.TemporaryDirectory() as tmp:
            report = self.runner.generate(words, Path(tmp) / 'entries.jsonl', fail, 1, 0)
        self.assertEqual(len(attempts), 3)
        self.assertFalse(report['complete'])

    def test_time_budget_stops_before_starting_another_batch(self):
        def forbidden(_):
            self.fail('provider called after time budget exhausted')
        with tempfile.TemporaryDirectory() as tmp:
            report = self.runner.generate(self.words, Path(tmp) / 'entries.jsonl', forbidden, max_seconds=0)
        self.assertFalse(report['complete'])

    def test_provider_errors_classify_without_echoing_credentials(self):
        cases = {'usage_limit_reached token=secret': 'quota_exhausted', '429 Too Many Requests token=secret': 'rate_limit', '401 Unauthorized token=secret': 'authentication_failed', 'model_not_found': 'model_not_found', 'connection reset by peer': 'network_error', 'unrecognized message token=secret': 'no_validated_result'}
        for text, expected in cases.items():
            self.assertEqual(self.runner.classify_provider_error(text), expected)

    def test_provider_retry_waits_before_retry(self):
        attempts = []
        def provider(_):
            attempts.append(1)
            if len(attempts) == 1:
                raise ValueError('codex execution failed (reason=network_error)')
            return [self.entry]
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.runner.time, 'sleep') as sleep:
            report = self.runner.generate(self.words, Path(tmp) / 'entries.jsonl', provider, retries=1)
            sleep.assert_called_once_with(20)
        self.assertTrue(report['complete'])

    def test_partial_batch_keeps_valid_words_and_retries_only_invalid(self):
        words = self.words + [{**self.words[0], 'id': 'w2', 'text': 'pear', 'normalized_text': 'pear'}]
        second = {**self.entry, 'word_id': 'w2', 'word': 'pear'}
        calls = []
        def provider(batch):
            calls.append([w['id'] for w in batch])
            if len(calls) == 1:
                return [self.entry, {**second, 'senses': []}]
            return [second]
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'entries.jsonl'
            report = self.runner.generate(words, output, provider, retries=1)
            self.assertTrue(report['complete'])
            self.assertEqual(len(self.runner.read_jsonl(output)), 2)
        self.assertEqual(calls, [['w1', 'w2'], ['w2']])

    def test_partial_batch_checkpoint_survives_invalid_word_exhaustion(self):
        words = self.words + [{**self.words[0], 'id': 'w2', 'text': 'pear', 'normalized_text': 'pear'}]
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'entries.jsonl'
            report = self.runner.generate(words, output, lambda _: [self.entry], retries=0)
            self.assertEqual(report['generated_words'], 1)
            self.assertEqual(self.runner.read_jsonl(output), [self.entry])


if __name__ == '__main__':
    unittest.main()
