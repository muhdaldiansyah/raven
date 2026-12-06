"""Extract measured Kapitsa timings and cross-check them against Raven records."""
import json
from pathlib import Path
import re
from statistics import median

LINE = re.compile(r'\[kapitsa\] chat: prompt (\d+) \(cached (\d+)\) in (\d+) ms .*?, (\d+) tokens in (\d+) ms \(([0-9.]+) tok/s\), (stop|length), thinking: (\w+), KFlash \(([^)]+)\): .*?, (\d+) drafts accepted')


def analyze(directory):
    directory = Path(directory)
    responses = [json.loads(line) for line in (directory / 'responses.jsonl').read_text().splitlines()]
    matches = [m for line in (directory / 'server.log').read_text().splitlines() if (m := LINE.search(line))]
    if len(matches) != len(responses):
        raise ValueError('Server timing count does not match Raven response count')
    rows = []
    for response, match in zip(responses, matches):
        prompt, cached, prefill_ms, generated, decode_ms = map(int, match.group(1, 2, 3, 4, 5))
        rate, finish, thinking, kflash, drafts = match.group(6, 7, 8, 9, 10)
        usage = response['result']['usage']
        if (prompt != usage['input_tokens'] or cached != usage['cached_tokens']
                or generated != usage['charged_output_tokens'] or prefill_ms <= 0
                or finish != {'answered':'stop', 'truncated':'length'}.get(response['result']['status'])):
            raise ValueError(f"Token accounting or finish mismatch for {response['id']}")
        rows.append({'id': response['id'], 'prompt_tokens': prompt, 'cached_tokens': cached,
                     'uncached_tokens': prompt - cached, 'prefill_ms': prefill_ms,
                     'uncached_prefill_tokens_per_second': (prompt - cached) * 1000 / prefill_ms,
                     'output_tokens': generated, 'decode_ms': decode_ms,
                     'provider_decode_tokens_per_second': float(rate), 'finish': finish,
                     'thinking': thinking, 'kflash': kflash, 'drafts_accepted': int(drafts)})
    if any(r['thinking'] != 'off' or r['kflash'] != 'none' or r['drafts_accepted'] for r in rows):
        raise ValueError('Provider log indicates uncontrolled thinking or speculation')
    return {'run': directory.name, 'records': rows,
            'median_uncached_prefill_tokens_per_second': median(r['uncached_prefill_tokens_per_second'] for r in rows),
            'median_provider_decode_tokens_per_second': median(r['provider_decode_tokens_per_second'] for r in rows)}


if __name__ == '__main__':
    import sys
    print(json.dumps(analyze(sys.argv[1]), indent=2))
