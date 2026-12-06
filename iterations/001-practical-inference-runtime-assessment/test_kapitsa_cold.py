import unittest
from unittest.mock import patch
import run_kapitsa_cold as cold


class ColdRunTests(unittest.TestCase):
    def test_stops_immediately_on_cache_hit(self):
        answers = [dict(outcome='workload_finished_check_results', calls=1, cached_tokens=0, guard_reason=None),
                   dict(outcome='workload_finished_check_results', calls=1, cached_tokens=8, guard_reason=None)]
        with patch.object(cold, 'run', side_effect=answers) as call:
            self.assertEqual(len(cold.run_all()), 2)
            self.assertEqual(call.call_count, 2)

    def test_all_sixteen_are_separate_controlled_calls(self):
        result = dict(outcome='workload_finished_check_results', calls=1, cached_tokens=0, guard_reason=None)
        with patch.object(cold, 'run', return_value=result) as call:
            self.assertEqual(len(cold.run_all()), 16)
            self.assertEqual([c.kwargs['prompt_index'] for c in call.call_args_list], list(range(16)))
            self.assertTrue(all(c.kwargs['native_cache'] is False for c in call.call_args_list))


if __name__ == '__main__': unittest.main()
