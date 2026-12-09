import json
import tempfile
import unittest
from pathlib import Path
from backend.app import initialize, dispatch

class APITest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / 'test.sqlite3')
        self.source = Path(self.tmp.name) / 'stats.json'
        self.source.write_text(json.dumps({
            'score': {'count': 10, 'min': 0, 'max': 9, 'mean': 4,
                      'cellarea_m2': 100, 'percentiles': [1, 2, 3, 4]},
            'del': {'count': 4, 'min': 1, 'max': 8, 'mean': 5,
                    'cellarea_m2': 100, 'percentiles': [2, 3, 4, 5]}}))
        initialize(self.db, self.source)

    def tearDown(self):
        self.tmp.cleanup()

    def test_layers_and_area(self):
        status, body = dispatch(self.db, '/api/v1/layers/score')
        self.assertEqual(status, 200)
        self.assertAlmostEqual(body['area_km2'], 0.001)
        self.assertEqual(body['percentiles'], [1, 2, 3, 4])

    def test_comparison_and_missing(self):
        self.assertEqual(dispatch(self.db, '/api/v1/comparison')[1]['count_difference'], 6)
        self.assertEqual(dispatch(self.db, '/api/v1/layers/unknown')[0], 404)

    def test_import_is_idempotent(self):
        initialize(self.db, self.source)
        self.assertEqual(len(dispatch(self.db, '/api/v1/layers')[1]['layers']), 2)

if __name__ == '__main__':
    unittest.main()
