"""Run generation, then synchronize a verified backup snapshot; no deployment."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent
BRANCH = 'backup/fusio-independent-dictionary-20261201'
REMOTE = 'ubuntu@43.142.125.99'
ARCHIVE = '/home/ubuntu/deliveries/independent-dictionary-backup-20261201'
SSH = ['-i', 'C:/Users/13069/.ssh/tencent_cloud_fusion_com_ed25519', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', '-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile=C:/Users/13069/.ssh/known_hosts_fusio']


def run(command):
    return subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True, encoding='utf-8').stdout.strip()


def synchronize():
    if run(['git', 'branch', '--show-current']) != BRANCH:
        raise RuntimeError('Unexpected worktree branch')
    subprocess.run([sys.executable, 'tools/independent_dictionary/runner.py', '--manifest', 'manifest/words.jsonl', '--output', 'independent-content/entries.jsonl', '--validate-only'], cwd=ROOT, check=False, capture_output=True)
    report = json.loads((ROOT / 'independent-content/report.json').read_text(encoding='utf-8'))
    if report['errors']:
        raise RuntimeError('Invalid generated checkpoint')
    if report['complete']:
        run([sys.executable, 'tools/independent_dictionary/runner.py', '--manifest', 'manifest/words.jsonl', '--output', 'independent-content/entries.jsonl', '--validate-only', '--books', 'manifest/books.jsonl', '--memberships', 'manifest/membership.jsonl', '--sqlite', 'independent-content/content.sqlite'])
    files = [Path('.gitignore'), Path('README-independent-dictionary.md'), Path('GENERATION-STATUS.md'), Path('export_dictionary_manifest.py'), Path('run_backup_job.py'), Path('inventory-checksums.json')]
    for directory in ('manifest', 'independent-content', 'tools/independent_dictionary'):
        base = ROOT / directory
        if base.exists():
            files.extend(f.relative_to(ROOT) for f in base.rglob('*') if f.is_file() and '__pycache__' not in f.parts and (f.name != 'job-state.json' or bool(json.loads(f.read_text(encoding='utf-8')).get('finished_at'))) and not f.name.endswith('.tmp') and (f.suffix != '.sqlite' or report['complete']))
    for directory in ('docs/superpowers/specs', 'docs/superpowers/plans'):
        files.extend(f.relative_to(ROOT) for f in (ROOT / directory).glob('*independent*') if f.is_file())
    staged_before = set(run(['git', 'diff', '--cached', '--name-only']).splitlines())
    if staged_before - ({p.as_posix() for p in files} | {'snapshot-checksums.json'}):
        raise RuntimeError('Unrelated staged files; refusing commit')
    run(['git', 'add', '--', *[str(p) for p in files]])
    hashes = {p.as_posix(): hashlib.sha256(subprocess.run(['git', 'show', ':' + p.as_posix()], cwd=ROOT, check=True, capture_output=True).stdout).hexdigest() for p in files}
    (ROOT / 'snapshot-checksums.json').write_text(json.dumps(hashes, indent=2) + '\n', encoding='utf-8')
    files.append(Path('snapshot-checksums.json'))
    staged = set(run(['git', 'diff', '--cached', '--name-only']).splitlines())
    if staged - {p.as_posix() for p in files}:
        raise RuntimeError('Unrelated staged files; refusing commit')
    run(['git', 'add', '--', *[str(p) for p in files]])
    if run(['git', 'diff', '--cached', '--name-only']):
        run(['git', 'commit', '-m', 'Build independent dictionary backup snapshot'])
    commit = run(['git', 'rev-parse', 'HEAD'])
    run(['git', 'push', 'origin', 'HEAD:refs/heads/' + BRANCH])
    remote_commit = run(['git', 'ls-remote', 'origin', 'refs/heads/' + BRANCH]).split()[0]
    if remote_commit != commit:
        raise RuntimeError('GitHub commit verification failed')
    bundle = ROOT.parent / 'dictionary-snapshot.tar.gz'
    # Archive committed blobs, never a concurrently changing live progress file.
    run(['git', '-c', 'core.autocrlf=false', '-c', 'core.eol=lf', 'archive', '--format=tar.gz', '--output=' + str(bundle), commit, '--', *[p.as_posix() for p in files]])
    digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
    target = ARCHIVE + '/snapshots/' + commit
    run(['ssh', *SSH, REMOTE, 'mkdir -p ' + target])
    run(['scp', *SSH, str(bundle), REMOTE + ':' + target + '/snapshot.tar.gz'])
    remote_hash = run(['ssh', *SSH, REMOTE, 'sha256sum ' + target + '/snapshot.tar.gz']).split()[0]
    if remote_hash != digest:
        raise RuntimeError('Server archive checksum mismatch')
    run(['ssh', *SSH, REMOTE, 'tar -xzf ' + target + '/snapshot.tar.gz -C ' + target])
    receipt = {'git_commit':commit, 'branch':BRANCH, 'server_snapshot':target, 'archive_sha256':digest, 'synced_at':datetime.now(timezone.utc).isoformat(), 'deployed':False}
    path = ROOT.parent / 'sync-receipt.json'
    path.write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    run(['scp', *SSH, str(path), REMOTE + ':' + ARCHIVE + '/sync-receipt.json'])
    return receipt


if __name__ == '__main__':
    os.environ['GIT_TERMINAL_PROMPT'] = '0'
    os.chdir(ROOT)
    if '--sync-only' not in sys.argv:
        status = subprocess.run([sys.executable, 'tools/independent_dictionary/runner.py', '--manifest', 'manifest/words.jsonl', '--output', 'independent-content/entries.jsonl', '--batch-size', '50', '--retries', '1', '--model', 'gpt-6.1-sol', '--books', 'manifest/books.jsonl', '--memberships', 'manifest/membership.jsonl', '--sqlite', 'independent-content/content.sqlite'], cwd=ROOT).returncode
        # Incomplete output is still archived honestly as an unfinished checkpoint.
        print('generation_exit=' + str(status), flush=True)
    print(json.dumps(synchronize()), flush=True)
