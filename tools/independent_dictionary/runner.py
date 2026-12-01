"""Build an independent, resumable content backup; never opens the live DB."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time

PARTS_OF_SPEECH = {'noun', 'verb', 'adjective', 'adverb', 'pronoun', 'determiner', 'article', 'preposition', 'conjunction', 'interjection', 'auxiliary verb', 'modal verb', 'number', 'numeral', 'phrase', 'exclamation', 'prefix', 'suffix', 'abbreviation', 'proper noun', 'particle', 'phrasal verb', 'contraction', 'combining form'}


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8-sig').splitlines() if line.strip()] if Path(path).exists() else []


def atomic_json(path, value):
    path = Path(path)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(temp, path)


def validate(words, entries):
    expected = {w['id']: w for w in words}
    errors = []
    warnings = []
    counts = Counter(e.get('word_id') for e in entries)
    if len(expected) != len(words):
        errors.append('duplicate manifest word IDs')
    valid_ids = set()
    for entry in entries:
        wid = entry.get('word_id')
        issues = []
        if wid not in expected:
            errors.append('unknown word ID: ' + str(wid))
            continue
        word = expected[wid]
        if entry.get('word') != word['text']:
            issues.append('wrong word text')
        if entry.get('source') != 'fusio_original_ai' or entry.get('review_status') != 'unreviewed':
            issues.append('invalid source or review status')
        provenance = entry.get('provenance', {})
        if not isinstance(provenance, dict) or any(not isinstance(provenance.get(key), str) or not provenance[key].strip() for key in ('provider', 'model', 'prompt_version', 'generated_at')):
            issues.append('missing generation provenance')
        senses = entry.get('senses')
        if not isinstance(senses, list) or not senses:
            issues.append('no senses')
        else:
            for sense in senses:
                if not isinstance(sense, dict):
                    issues.append('invalid sense')
                    continue
                for key in ('part_of_speech', 'definition', 'example'):
                    if not isinstance(sense.get(key), str) or not sense[key].strip():
                        issues.append('empty ' + key)
                definition = str(sense.get('definition', '')).lower()
                normalized = word['normalized_text'].lower()
                if sense.get('part_of_speech') not in PARTS_OF_SPEECH:
                    issues.append('unknown part of speech')
                if normalized and re.search(r'(?<![a-z])' + re.escape(normalized) + r'(?![a-z])', definition):
                    issues.append('circular headword definition')
                if any(phrase in definition for phrase in ('learner-friendly', 'study meaning for', 'todo', 'definition of the word')):
                    issues.append('placeholder definition')
                if not 4 <= len(definition.split()) <= 24:
                    warnings.append(str(wid) + ': definition length outside preferred 4-24 words')
                example_tokens = re.findall(r"[a-z]+", str(sense.get('example', '')).lower())
                if normalized and not any(t.startswith(normalized.rstrip('e')) for t in example_tokens):
                    warnings.append(str(wid) + ': example headword/form requires review')
        if counts[wid] != 1:
            issues.append('duplicate output word ID')
        if issues:
            errors.append(str(wid) + ': ' + '; '.join(sorted(set(issues))))
        else:
            valid_ids.add(wid)
    missing = sorted(set(expected) - valid_ids)
    return {'expected_words': len(words), 'generated_words': len(valid_ids), 'missing_word_ids': missing,
            'errors': errors, 'warnings': warnings, 'complete': not missing and not errors,
            'human_reviewed_words': 0, 'human_review_complete': False,
            'review_note': 'Automated structural validation only. Semantic accuracy and legal clearance are not certified.'}


def generate(words, output, provider, batch_size=25, retries=2, max_seconds=None):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    entries = read_jsonl(output)
    baseline = validate(words, entries)
    # Never discard or silently overwrite corrupt existing checkpoints.
    if baseline['errors']:
        raise ValueError('Existing checkpoint invalid: ' + '; '.join(baseline['errors'][:5]))
    existing_ids = {e['word_id'] for e in entries}
    pending = [w for w in words if w['id'] not in existing_ids]
    failures = []
    consecutive_failures = 0
    deadline = time.monotonic() + max_seconds if max_seconds is not None else float('inf')
    for offset in range(0, len(pending), batch_size):
        if time.monotonic() >= deadline:
            break
        batch = pending[offset:offset + batch_size]
        for attempt in range(retries + 1):
            if time.monotonic() >= deadline:
                break
            try:
                generated = provider(batch)
                report = validate(batch, generated)
                valid_ids = {word['id'] for word in batch} - set(report['missing_word_ids'])
                accepted = [entry for entry in generated if entry.get('word_id') in valid_ids]
                if accepted:
                    entries.extend(accepted)
                    temp = output.with_suffix('.jsonl.tmp')
                    temp.write_text(''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in entries), encoding='utf-8')
                    os.replace(temp, output)
                    checkpoint_report = validate(words, entries)
                    checkpoint_report['failed_batches'] = failures
                    atomic_json(output.parent / 'report.json', checkpoint_report)
                batch = [word for word in batch if word['id'] not in valid_ids]
                if batch:
                    raise ValueError(json.dumps(report))
                consecutive_failures = 0
                break
            except (ValueError, OSError, subprocess.SubprocessError) as error:
                if attempt < retries and ('codex execution failed' in str(error) or isinstance(error, (OSError, subprocess.SubprocessError))):
                    time.sleep(min(20, max(0, deadline - time.monotonic())))
                if attempt == retries:
                    failures.append({'word_ids': [w['id'] for w in batch], 'error_type': type(error).__name__, 'detail': str(error)[:1000]})
                    consecutive_failures += 1
        report = validate(words, entries)
        report['failed_batches'] = failures
        atomic_json(output.parent / 'report.json', report)
        if consecutive_failures >= 3:
            break
    report = validate(words, entries)
    report['failed_batches'] = failures
    atomic_json(output.parent / 'report.json', report)
    return report


def schema():
    sense = {'type': 'object', 'properties': {k: {'type': 'string'} for k in ('part_of_speech', 'definition', 'example')}, 'required': ['part_of_speech', 'definition', 'example'], 'additionalProperties': False}
    entry = {'type': 'object', 'properties': {'word_id': {'type': 'string'}, 'word': {'type': 'string'}, 'senses': {'type': 'array', 'items': sense}, 'source': {'type': 'string', 'enum': ['fusio_original_ai']}, 'review_status': {'type': 'string', 'enum': ['unreviewed']}}, 'required': ['word_id', 'word', 'senses', 'source', 'review_status'], 'additionalProperties': False}
    return {'type': 'object', 'properties': {'entries': {'type': 'array', 'items': entry}}, 'required': ['entries'], 'additionalProperties': False}


def classify_provider_error(text):
    """Return an allowlisted category only; never persist arbitrary provider logs."""
    # Prefer terminal error messages; do not classify quoted instructions in logs.
    lines = text.splitlines()
    terminal_errors = [line for line in lines if re.match(r'^\s*(?:ERROR:|error:|Error:)', line)]
    text = '\n'.join(terminal_errors or lines[-20:]).lower()
    for category, signatures in (
        ('quota_exhausted', ('usage_limit_reached', 'insufficient_quota', 'usage limit', 'quota exceeded', 'credit balance')),
        ('rate_limit', ('rate_limit', 'too many requests', 'status: 429', 'status=429', '429')),
        ('authentication_failed', ('unauthorized', 'invalid_api_key', 'token_expired', 'refresh token', '401', '403 forbidden')),
        ('model_not_found', ('model_not_found', 'model_not_in_accessible_catalog')),
        ('invalid_schema', ('invalid_json_schema', 'invalid schema', 'invalid response_format')),
        ('network_error', ('connection reset', 'connection refused', 'dns error', 'timed out', 'network', 'stream disconnected', 'connection closed', 'websocket')),
        ('server_error', ('internal server error', '502 bad gateway', '503 service unavailable', 'status: 500', 'status=500')),
    ):
        if any(signature in text for signature in signatures):
            return category
    return 'no_validated_result'


def codex_provider(batch, model=None):
    runtime = os.environ.get('CODEX_APP_RUNTIME_CLI_PATH')
    executable = runtime if runtime and Path(runtime).is_file() else shutil.which('codex.cmd') or shutil.which('codex')
    if not executable:
        raise OSError('codex CLI unavailable')
    prompt = ('Create original English vocabulary study notes for learners using Fusio. '
              'For each headword, help a learner understand its everyday meanings and use it naturally. '
              'Use your general language knowledge, without tools, browsing, file access, or consulting existing dictionary wording. '
              'Write each explanation independently in plain English, mainly using common A1-B1 words. '
              'Prefer a short phrase or sentence, usually 6-20 words; use a longer explanation only when needed for accuracy. '
              'Do not imitate any named publisher, copy or paraphrase dictionary text, or reuse known example sentences. '
              'Cover the common distinct meanings and parts of speech, usually 1-4 senses. Each sense needs one original natural short example. '
              'Never use the headword in its definition; no circular or placeholder definitions. Keep word IDs and word text exact. '
              'Input parts_of_speech are hints, not an instruction to invent meanings. Output source=fusio_original_ai and review_status=unreviewed. '
              'Allowed part_of_speech values: ' + ', '.join(sorted(PARTS_OF_SPEECH)) + '. '
              'Return only the specified JSON. Words:\n' + json.dumps(batch, ensure_ascii=False))
    with tempfile.TemporaryDirectory(prefix='fusio-dictionary-') as tmp:
        directory = Path(tmp)
        schema_path, result = directory / 'schema.json', directory / 'result.json'
        atomic_json(schema_path, schema())
        command = [executable, 'exec', '--ephemeral', '--skip-git-repo-check', '--sandbox', 'read-only', '--output-schema', str(schema_path), '-o', str(result), '-C', str(directory), '-']
        if model:
            command[2:2] = ['--model', model]
        command[2:2] = ['-c', 'model_reasoning_effort="low"']
        completed = subprocess.run(command, input=prompt, capture_output=True, text=True, encoding='utf-8', timeout=900)
        if completed.returncode or not result.exists():
            # Logs can contain service details: do not persist stdout/stderr.
            reason = classify_provider_error(completed.stderr + '\n' + completed.stdout)
            raise ValueError('codex execution failed (exit=' + str(completed.returncode) + ', reason=' + reason + ')')
        entries = json.loads(result.read_text(encoding='utf-8'))['entries']
        actual_model = re.search(r'^model:\s*(\S+)', completed.stderr, re.MULTILINE)
        for entry in entries:
            entry['provenance'] = {'provider': 'openai_codex_chatgpt', 'model': actual_model.group(1) if actual_model else model or 'not_reported', 'prompt_version': 'fusio-independent-v2-learning', 'generated_at': datetime.now(timezone.utc).isoformat()}
        return entries


def export_sqlite(words, entries, books, memberships, output):
    """Create a new content-only artifact. IDs deliberately differ from live entries."""
    output = Path(output)
    temporary = output.with_suffix('.sqlite.tmp')
    if temporary.exists():
        temporary.unlink()
    with closing(sqlite3.connect(temporary)) as db:
        db.executescript('''
            PRAGMA foreign_keys=ON;
            CREATE TABLE words(id TEXT PRIMARY KEY, text TEXT NOT NULL, normalized_text TEXT UNIQUE NOT NULL);
            CREATE TABLE entries(id TEXT PRIMARY KEY, word_id TEXT REFERENCES words(id), sense_order INTEGER, part_of_speech TEXT, definition TEXT, source TEXT, review_status TEXT, provenance_json TEXT);
            CREATE TABLE examples(id TEXT PRIMARY KEY, entry_id TEXT REFERENCES entries(id), sentence TEXT);
            CREATE TABLE books(id TEXT PRIMARY KEY, title TEXT);
            CREATE TABLE book_memberships(book_id TEXT REFERENCES books(id), word_id TEXT REFERENCES words(id), sequence_index INTEGER, PRIMARY KEY(book_id, sequence_index));
        ''')
        db.executemany('INSERT INTO words VALUES(?,?,?)', [(w['id'], w['text'], w['normalized_text']) for w in words])
        db.executemany('INSERT INTO books VALUES(?,?)', [(b['id'], b['title']) for b in books])
        by_normalized = {w['normalized_text']: w['id'] for w in words}
        db.executemany('INSERT INTO book_memberships VALUES(?,?,?)', [(m['book_id'], by_normalized[m['normalized_text']], m['sequence_index']) for m in memberships])
        for entry in entries:
            for number, sense in enumerate(entry['senses'], 1):
                eid = 'fusio-independent:' + entry['word_id'] + ':' + str(number)
                db.execute('INSERT INTO entries VALUES(?,?,?,?,?,?,?,?)', (eid, entry['word_id'], number, sense['part_of_speech'], sense['definition'], entry['source'], entry['review_status'], json.dumps(entry.get('provenance', {})),))
                db.execute('INSERT INTO examples VALUES(?,?,?)', (eid + ':example:1', eid, sense['example']))
        if db.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('content export has foreign key errors')
        db.commit()
    os.replace(temporary, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--batch-size', type=int, default=25)
    parser.add_argument('--retries', type=int, default=2)
    parser.add_argument('--limit', type=int)
    parser.add_argument('--validate-only', action='store_true')
    parser.add_argument('--model', default='gpt-6.1-sol')
    parser.add_argument('--books', type=Path)
    parser.add_argument('--memberships', type=Path)
    parser.add_argument('--sqlite', type=Path)
    parser.add_argument('--max-seconds', type=float)
    args = parser.parse_args()
    if args.batch_size < 1 or args.retries < 0 or args.limit is not None and args.limit < 1:
        parser.error('positive batch size/limit and nonnegative retries required')
    words = read_jsonl(args.manifest)
    if not words:
        parser.error('manifest is empty or absent')
    if args.limit:
        words = words[:args.limit]
    if args.validate_only:
        report = validate(words, read_jsonl(args.output))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(args.output.parent / 'report.json', report)
    else:
        report = generate(words, args.output, lambda batch: codex_provider(batch, args.model), args.batch_size, args.retries, args.max_seconds)
    if args.sqlite:
        if not args.books or not args.memberships or not report['complete']:
            parser.error('SQLite export requires books, memberships and complete validated content')
        export_sqlite(words, read_jsonl(args.output), read_jsonl(args.books), read_jsonl(args.memberships), args.sqlite)
    report['manifest_sha256'] = hashlib.sha256(args.manifest.read_bytes()).hexdigest()
    report['scope'] = 'limited_probe' if args.limit else 'full_manifest'
    atomic_json(args.output.parent / 'report.json', report)
    print(json.dumps({k: report[k] for k in ('expected_words', 'generated_words', 'complete', 'human_reviewed_words', 'scope')}))
    return 0 if report['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
