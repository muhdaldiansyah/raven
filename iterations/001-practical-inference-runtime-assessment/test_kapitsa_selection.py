import unittest
from run_kapitsa import select_workload


class SelectionTests(unittest.TestCase):
    def test_select_preserves_original_and_configuration(self):
        workload = {'max_output_tokens': 192, 'prompts': [{'id': 'a'}, {'id': 'b'}]}
        selected = select_workload(workload, 1)
        self.assertEqual(selected['prompts'], [{'id': 'b'}])
        self.assertEqual(selected['max_output_tokens'], 192)
        self.assertEqual(len(workload['prompts']), 2)

    def test_invalid_index_rejected(self):
        for index in (-1, 2, True):
            with self.subTest(index=index), self.assertRaises(ValueError):
                select_workload({'prompts': [{}, {}]}, index)


if __name__ == '__main__': unittest.main()
