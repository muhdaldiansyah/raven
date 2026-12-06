import json
from pathlib import Path
import tempfile
import unittest

from analyze_kapitsa import analyze


class TimingTests(unittest.TestCase):
    def fixture(self, root, *, cached=8, drafts=0):
        row = {'id': 'case', 'result': {'status': 'answered', 'usage': {'input_tokens': 10,
               'cached_tokens': cached, 'charged_output_tokens': 3}}}
        (root/'responses.jsonl').write_text(json.dumps(row)+'\n')
        (root/'server.log').write_text('[kapitsa] chat: prompt 10 (cached 8) in 100 ms (+1 ms), 3 tokens in 200 ms (10.0 tok/s), stop, thinking: off, KFlash (none): 2 cycles, 2 rows, '+str(drafts)+' drafts accepted\n')

    def test_uncached_prefill_and_provider_decode(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d); self.fixture(p)
            r = analyze(p)
            self.assertEqual(r['records'][0]['uncached_prefill_tokens_per_second'], 20)
            self.assertEqual(r['median_provider_decode_tokens_per_second'], 10)

    def test_rejects_token_disagreement_and_drafting(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d); self.fixture(p, cached=0)
            with self.assertRaises(ValueError): analyze(p)
            self.fixture(p, drafts=1)
            with self.assertRaises(ValueError): analyze(p)


if __name__ == '__main__': unittest.main()
