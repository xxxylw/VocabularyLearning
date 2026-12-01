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


if __name__ == '__main__':
    unittest.main()
