import importlib.util
from pathlib import Path
import unittest


class NightlyTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).with_name('nightly_job.py')
        self.assertTrue(path.exists(), 'nightly implementation missing')
        spec = importlib.util.spec_from_file_location('nightly', path)
        self.job = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.job)

    def test_shards_cover_all_words_once(self):
        words = [{'id': str(i)} for i in range(101)]
        shards = self.job.partition(words, 3)
        self.assertEqual(sorted(w['id'] for shard in shards for w in shard), sorted(w['id'] for w in words))
        self.assertLessEqual(max(map(len, shards)) - min(map(len, shards)), 1)

    def test_merge_rejects_duplicate_or_unknown_worker_ids(self):
        with self.assertRaises(ValueError):
            self.job.merge_unique([{'id': 'a'}], [[{'word_id': 'a'}], [{'word_id': 'a'}]])
        with self.assertRaises(ValueError):
            self.job.merge_unique([{'id': 'a'}], [[{'word_id': 'b'}]])

    def test_source_anomalies_excluded_from_generation_but_remain_in_full_audit(self):
        words = [{'id': str(i), 'text': 'w' + str(i)} for i in range(10)]
        anomalies = [{'id': str(i), 'reason': 'source verification required'} for i in range(5)]
        pending, audit = self.job.generation_scope(words, [{'word_id': '5'}], anomalies)
        self.assertEqual([w['id'] for w in pending], ['6', '7', '8', '9'])
        self.assertEqual(audit['expected_words'], 10)
        self.assertEqual(audit['excluded_source_anomaly_ids'], ['0', '1', '2', '3', '4'])
        self.assertEqual(audit['generation_target_words'], 5)
        self.assertEqual(len(words), 10)

    def test_unknown_source_anomaly_id_is_rejected(self):
        with self.assertRaises(ValueError):
            self.job.generation_scope([{'id': 'a'}], [], [{'id': 'foreign', 'reason': 'typo'}])


if __name__ == '__main__':
    unittest.main()
