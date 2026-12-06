"""Run the frozen controlled Kapitsa session after a fresh, complete safety admission."""
import argparse
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from raven.model import LocalModel
from admission import evaluate
from monitor import Monitor
from platform_macos import inv, sample, terminate_owned
from workload_runner import execute, load_workload

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EVIDENCE = HERE / 'evidence'
MODEL = ROOT / 'models/kapitsa/models/qwen3.5-4b-4bit'
BINARY = ROOT / 'bin/kapitsa/kapitsa'
MODEL_ID = 'pira-qwen35-4b'
PORT = 18081
WORKLOAD_SHA = 'a2c73755f55a23c3164793d197791d1dd73f8f75f65e3f51ee77fa5d2c0528f4'
BINARY_SHA = '9d1059325468c8f7fb40a33f679228678ea77a0593f4b507439de3585a83391a'
DEADLINE = datetime.datetime(2026, 12, 6, 17, 2, 28, tzinfo=datetime.timezone.utc)


def digest(path):
    with path.open('rb') as f:
        fcntl.fcntl(f.fileno(), 48, 1)  # F_NOCACHE
        return hashlib.file_digest(f, 'sha256').hexdigest()


def verify_assets():
    old = json.loads((EVIDENCE/'kapitsa-model-integrity.json').read_text())['items']
    if not old or any(not x.get('match') for x in old.values()):
        raise RuntimeError('Prior model integrity evidence invalid')
    for rel, expected in old.items():
        path = (MODEL / rel).resolve()
        if not path.is_relative_to(MODEL.resolve()) or digest(path) != expected['sha256']:
            raise RuntimeError(f'Model asset integrity failed: {rel}')
    if digest(BINARY) != BINARY_SHA:
        raise RuntimeError('Kapitsa binary integrity failed')
    load_workload(WORKLOAD_SHA)


def observation(run_dir):
    inv.verify_clean(PORT)
    power = subprocess.run(['pmset', '-g', 'batt'], check=True, text=True, capture_output=True).stdout
    if "Now drawing from 'AC Power'" not in power:
        raise RuntimeError('AC power required')
    rows = []
    start = time.monotonic()
    with (run_dir/'preflight.jsonl').open('x') as f:
        while True:
            mem = inv.clean_sample(PORT)
            native = inv.system_footprint()
            row = {'elapsed_seconds': time.monotonic()-start, 'utc': mem['utc'], 'pressure': mem['pressure'],
                   'native_bytes': native['sys_footprint'], 'compressor_bytes': mem['compressor_bytes'],
                   'swap_mib': mem['swap_mib'], 'swapouts': mem['swapouts'],
                   'model_processes': mem['model_processes'], 'model_ports_open': mem['model_ports_open']}
            rows.append(row); f.write(json.dumps(row)+'\n'); f.flush()
            if row['elapsed_seconds']-rows[0]['elapsed_seconds'] >= 60:
                break
            time.sleep(max(0, start + len(rows) - time.monotonic()))
    decision = evaluate(rows, 'kapitsa')
    (run_dir/'admission.json').write_text(json.dumps({'power': power, 'decision': decision}, indent=2)+'\n')
    if not decision['memory_check_passed']:
        raise RuntimeError('Memory admission failed: '+decision['reason'])
    inv.verify_clean(PORT)
    return rows[-1]


def select_workload(workload, prompt_index):
    if prompt_index is None:
        return workload
    if type(prompt_index) is not int or not 0 <= prompt_index < len(workload['prompts']):
        raise ValueError('Prompt index outside frozen workload')
    return {**workload, 'prompts': [workload['prompts'][prompt_index]]}


def run(*, native_cache=False, prompt_index=None):
    if datetime.datetime.now(datetime.timezone.utc) >= DEADLINE:
        raise RuntimeError('Eight-hour iteration wall-clock budget expired')
    run_id = datetime.datetime.now(datetime.timezone.utc).strftime('kapitsa-%Y%m%dT%H%M%SZ')
    run_dir = EVIDENCE / 'runs' / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    data_dir = Path.home()/'.local/share/raven-pira/001'/run_id
    data_dir.mkdir(parents=True, exist_ok=False)
    caffeinate = subprocess.Popen(['/usr/bin/caffeinate', '-i', '-w', str(os.getpid())])
    child = guard = None
    result = {'run_id':run_id, 'outcome':'incomplete', 'track':'B', 'cache_mode':'native' if native_cache else 'controlled_off', 'prompt_index':prompt_index}
    try:
        verify_assets()
        baseline = observation(run_dir)
        if datetime.datetime.now(datetime.timezone.utc) >= DEADLINE:
            raise RuntimeError('Eight-hour iteration wall-clock budget expired')
        argv = [str(BINARY), 'serve', '--model', str(MODEL), '--model-id', MODEL_ID, '--private', '--local',
                '--port', str(PORT), '--context', '1024', '--slots', '1', '--disk-cache', '0',
                '--dflash', 'none', '--spec', '0', '--profile', 'precise', '--idle-unload', '0']
        env = {'HOME':str(Path.home()),'PATH':'/usr/bin:/bin','TMPDIR':os.environ.get('TMPDIR','/tmp'),
               'KAPITSA_HOME':str(data_dir),'KAPITSA_NO_AUTO_UPDATE':'1'}
        (run_dir/'launch.json').write_text(json.dumps({'argv':argv,'environment':env},indent=2)+'\n')
        start=time.monotonic()
        with (run_dir/'server.log').open('xb') as log:
            child = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True)
            def guarded_sample(pid):
                if datetime.datetime.now(datetime.timezone.utc) >= DEADLINE:
                    raise RuntimeError("Eight-hour iteration wall-clock budget expired")
                return sample(pid)
            guard = Monitor(child, guarded_sample, terminate_owned, run_dir/'telemetry.jsonl', baseline['compressor_bytes'], baseline['swapouts'])
            guard.start()
            if not guard.first_sample.wait(2):
                raise RuntimeError('Initial live guard sample unavailable')
            model=LocalModel(f'http://127.0.0.1:{PORT}/v1/chat/completions',MODEL_ID)
            while True:
                guard.check()
                if time.monotonic()-start > 120:
                    raise RuntimeError('Startup deadline exceeded')
                try:
                    model.verify(seconds=2, require_health=True)
                    break
                except Exception:
                    time.sleep(.25)
            result['startup_seconds']=time.monotonic()-start
            workload = select_workload(load_workload(WORKLOAD_SHA), prompt_index)
            execute(model, workload, run_dir/'responses.jsonl', identity=MODEL_ID, check_guard=guard.check, allow_cached=native_cache)
            rows = [json.loads(line) for line in (run_dir/'responses.jsonl').read_text().splitlines()]
            result['calls'] = len(rows)
            valid = all(row.get('result', {}).get('status') in ('answered', 'truncated') and row['result'].get('output') == row.get('streamed_text') for row in rows)
            result['outcome'] = 'workload_finished_check_results' if len(rows) == len(workload['prompts']) and valid else 'workload_incomplete'
            result['cached_tokens'] = sum(row.get('result', {}).get('usage', {}).get('cached_tokens', 0) for row in rows)
    except Exception as exc:
        result['error']=str(exc)
    finally:
        if child:
            terminate_owned(child)
        if guard:
            guard.close()
            result['guard_reason']=guard.reason
        caffeinate.terminate(); caffeinate.wait(timeout=3)
        result['finished_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat()
        (run_dir/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--native-cache', action='store_true', help='record the separate native in-memory prefix reuse arm')
    parser.add_argument('--prompt-index', type=int, choices=range(16), help='run one frozen prompt on a freshly started server')
    options = parser.parse_args()
    run(native_cache=options.native_cache, prompt_index=options.prompt_index)
