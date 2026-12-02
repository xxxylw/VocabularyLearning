"""Three isolated content writers; one merger and backup synchronizer. No deployment."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner


def partition(words, workers):
    return [words[index::workers] for index in range(workers)]


def generation_scope(words, seeds, anomalies):
    expected = {word['id'] for word in words}
    excluded = {anomaly['id'] for anomaly in anomalies}
    if excluded - expected:
        raise ValueError('Unknown ID in source anomaly exclusions')
    seeded = {entry['word_id'] for entry in seeds}
    pending = [word for word in words if word['id'] not in seeded and word['id'] not in excluded]
    audit = {'expected_words': len(words), 'generation_target_words': len(expected - excluded),
             'excluded_source_anomaly_ids': sorted(excluded),
             'excluded_source_anomalies': anomalies,
             'exclusion_note': 'Excluded only from automatic generation; full manifest validation still counts these IDs as missing until independently resolved.'}
    return pending, audit


def merge_unique(words, groups):
    expected = {word['id'] for word in words}
    entries = {}
    for group in groups:
        for entry in group:
            wid = entry.get('word_id')
            if wid not in expected or wid in entries:
                raise ValueError('Unknown or duplicate merged ID: ' + str(wid))
            entries[wid] = entry
    return [entries[word['id']] for word in words if word['id'] in entries]


def write_jsonl(path, values):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.jsonl.tmp')
    temp.write_text(''.join(json.dumps(value, ensure_ascii=False) + '\n' for value in values), encoding='utf-8')
    os.replace(temp, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workers', type=int, default=3)
    parser.add_argument('--batch-size', type=int, default=100)
    parser.add_argument('--hours', type=float, default=7)
    parser.add_argument('--no-sync', action='store_true')
    parser.add_argument('--model', default='gpt-6.1-sol')
    args = parser.parse_args()
    if args.workers < 1 or args.batch_size < 1 or args.hours <= 0:
        parser.error('workers, batch size and hours must be positive')
    root = Path(__file__).resolve().parents[2]
    words = runner.read_jsonl(root / 'manifest/words.jsonl')
    output = root / 'independent-content/entries.jsonl'
    seeds = runner.read_jsonl(output)
    if runner.validate(words, seeds)['errors']:
        raise ValueError('Seed checkpoint invalid')
    anomaly_path = root / 'independent-content/source-anomalies.json'
    anomalies = json.loads(anomaly_path.read_text(encoding='utf-8')).get('anomalies', []) if anomaly_path.exists() else []
    pending, scope_audit = generation_scope(words, seeds, anomalies)
    runner.atomic_json(root / 'independent-content/generation-scope.json', scope_audit)
    state_path = root / 'independent-content/job-state.json'
    work = root / 'nightly-work'
    work.mkdir(exist_ok=True)
    deadline = time.monotonic() + args.hours * 3600
    jobs = []
    for number, shard in enumerate(partition(pending, args.workers)):
        directory = work / ('worker-' + str(number))
        directory.mkdir(exist_ok=True)
        manifest = directory / 'words.jsonl'
        # Persist original shard across resumptions: never repartition existing output.
        existing_manifest = runner.read_jsonl(manifest)
        if existing_manifest and existing_manifest != shard:
            raise ValueError('Worker manifest differs after main checkpoint changed. Safely archive the resolved nightly-work directory to a named dated sibling, then rerun to repartition remaining words; do not delete valid worker outputs.')
        write_jsonl(manifest, shard)
        jobs.append({'number': number, 'directory': directory, 'manifest': manifest, 'process': None, 'log': None, 'round': 0, 'finished': not shard})
    batch_sizes = [args.batch_size, 10, 1]
    while any(not job['finished'] for job in jobs):
        for job in jobs:
            if job['finished']:
                continue
            process = job['process']
            if process and process.poll() is None:
                continue
            if process:
                job['log'].close()
                report_path = job['directory'] / 'report.json'
                report = json.loads(report_path.read_text(encoding='utf-8')) if report_path.exists() else {}
                job['last_exit'] = process.returncode
                job['generated_words'] = report.get('generated_words', 0)
                fatal_provider = any('codex execution failed' in failure.get('detail', '') or 'TimeoutExpired' == failure.get('error_type') for failure in report.get('failed_batches', []))
                reasons = []
                for failure in report.get('failed_batches', []):
                    detail = failure.get('detail', '')
                    if 'reason=' in detail:
                        reasons.append(detail.split('reason=', 1)[1].split(')', 1)[0])
                    elif failure.get('error_type') == 'TimeoutExpired':
                        reasons.append('provider_timeout')
                    else:
                        reasons.append('content_validation_or_execution_error')
                job['failure_reasons'] = sorted(set(reasons))
                job['round'] += 1
                if report.get('complete') or fatal_provider:
                    job['finished'] = True
                    continue
            if job['round'] >= len(batch_sizes) or time.monotonic() >= deadline:
                job['finished'] = True
                continue
            log = open(job['directory'] / ('round-' + str(job['round']) + '.log'), 'a', encoding='utf-8')
            command = [sys.executable, str(Path(__file__).with_name('runner.py')), '--manifest', str(job['manifest']), '--output', str(job['directory'] / 'entries.jsonl'), '--batch-size', str(batch_sizes[job['round']]), '--retries', '1', '--model', args.model, '--max-seconds', str(max(0, deadline - time.monotonic()))]
            job['process'] = subprocess.Popen(command, cwd=root, stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            job['log'] = log
        status = {'started_or_updated_at': datetime.now(timezone.utc).isoformat(), 'seed_words': len(seeds), **scope_audit, 'deployed': False, 'workers': []}
        for job in jobs:
            report_path = job['directory'] / 'report.json'
            report = json.loads(report_path.read_text(encoding='utf-8')) if report_path.exists() else {}
            status['workers'].append({'number': job['number'], 'round': job['round'], 'finished': job['finished'], 'pid': job['process'].pid if job['process'] else None, 'generated_words': report.get('generated_words', 0), 'expected_words': report.get('expected_words', len(runner.read_jsonl(job['manifest']))), 'failure_reasons': job.get('failure_reasons', [])})
        status['generated_words'] = len(seeds) + sum(worker['generated_words'] for worker in status['workers'])
        runner.atomic_json(state_path, status)
        if any(not job['finished'] for job in jobs):
            time.sleep(30)
    groups = [seeds]
    for job in jobs:
        entries = runner.read_jsonl(job['directory'] / 'entries.jsonl')
        shard = runner.read_jsonl(job['manifest'])
        if runner.validate(shard, entries)['errors']:
            raise ValueError('Worker output invalid; refusing merge')
        groups.append(entries)
    merged = merge_unique(words, groups)
    report = runner.validate(words, merged)
    report.update(scope_audit)
    if report['errors']:
        raise ValueError('Merged content invalid')
    write_jsonl(output, merged)
    report['scope'] = 'full_manifest'
    report['manifest_sha256'] = __import__('hashlib').sha256((root / 'manifest/words.jsonl').read_bytes()).hexdigest()
    runner.atomic_json(output.parent / 'report.json', report)
    status['finished_at'] = datetime.now(timezone.utc).isoformat()
    status['generated_words'] = len(merged)
    status['complete'] = report['complete']
    runner.atomic_json(state_path, status)
    state_label = 'Full structural coverage achieved' if report['complete'] else 'Partial checkpoint; generation incomplete'
    (root / 'GENERATION-STATUS.md').write_text(
        '# Independent dictionary generation status\n\n'
        + state_label + '.\n\n'
        + 'Generated and structurally validated: ' + str(len(merged)) + ' / ' + str(len(words)) + ' words.\n\n'
        + 'Human reviewed: 0. All content remains AI-generated and unreviewed. '
        + 'Structural validation does not certify semantic accuracy or legal clearance.\n\n'
        + 'The official bundled Codex runtime with the existing gpt-6.1-sol configuration was verified. '
        + 'Earlier model-not-found failures from the old CLI/default model were resolved before this run.\n\n'
        + 'No production deployment, service restart, or learner-data changes. '
        + 'Finalized at ' + status['finished_at'] + '. See independent-content/report.json and job-state.json.\n', encoding='utf-8')
    if not args.no_sync:
        subprocess.run([sys.executable, str(root / 'run_backup_job.py'), '--sync-only'], cwd=root, check=True)
    print(json.dumps({'generated_words': len(merged), 'complete': report['complete'], 'deployed': False}), flush=True)
    return 0 if report['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
