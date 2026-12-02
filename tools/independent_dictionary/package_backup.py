"""Package content and explicit source exceptions without claiming raw full coverage."""
from __future__ import annotations
import argparse
from contextlib import closing
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner

CONTENT_TABLES = {'words', 'entries', 'examples', 'books', 'book_memberships', 'headword_aliases', 'source_quarantine', 'build_metadata'}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build(words, entries, books, memberships, anomalies, resolutions, output, entries_sha256):
    report = runner.validate(words, entries)
    if report['errors']:
        raise ValueError('Entries fail structural validation')
    by_id = {word['id']: word for word in words}
    defined = {entry['word_id'] for entry in entries}
    anomaly_by_id = {anomaly['id']: anomaly for anomaly in anomalies}
    if len(anomaly_by_id) != len(anomalies) or set(anomaly_by_id) - set(by_id):
        raise ValueError('Unknown or duplicate source anomaly ID')
    aliases = {}
    for resolution in resolutions:
        raw = resolution['raw_word_id']
        canonical = resolution['canonical_word_id']
        if resolution.get('status') != 'resolved_alias' or raw not in anomaly_by_id or raw in defined or raw in aliases or raw == canonical or canonical not in defined:
            raise ValueError('Alias must resolve one missing source anomaly to a distinct defined canonical word')
        if not resolution.get('evidence'):
            raise ValueError('Alias requires recorded source evidence')
        aliases[raw] = resolution
    quarantine = {wid: anomaly for wid, anomaly in anomaly_by_id.items() if wid not in aliases and wid not in defined}
    missing = set(report['missing_word_ids'])
    if missing != set(aliases) | set(quarantine):
        raise ValueError('Every missing ID must be explicitly resolved as an alias or quarantined')
    accounted = defined | set(aliases) | set(quarantine)
    if accounted != set(by_id) or len(defined) + len(aliases) + len(quarantine) != len(words):
        raise ValueError('Raw source accounting does not cover every word exactly once')
    report.update({'eligible_complete': True, 'source_accounted_words': len(accounted), 'source_defined_words': len(defined),
                   'resolved_alias_words': len(aliases), 'unresolved_quarantine_words': len(quarantine),
                   'resolved_alias_ids': sorted(aliases), 'quarantined_word_ids': sorted(quarantine),
                   'accounting_equation': str(len(defined)) + ' defined + ' + str(len(aliases)) + ' resolved alias + ' + str(len(quarantine)) + ' unresolved source exceptions = ' + str(len(words)) + ' raw source words',
                   'entries_sha256': entries_sha256, 'packaged_at': datetime.now(timezone.utc).isoformat(),
                   'scope_note': 'Raw words are preserved. Aliases are explicit references, not fabricated raw definitions. Quarantine entries remain unresolved. eligible_complete is not full raw definition coverage or human review.'})
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = output.with_name(output.name + '.building')
    runner.export_sqlite(words, entries, books, memberships, stage)
    with closing(sqlite3.connect(stage)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.executescript('''
            CREATE TABLE headword_aliases(raw_word_id TEXT PRIMARY KEY REFERENCES words(id), canonical_word_id TEXT NOT NULL REFERENCES words(id), status TEXT NOT NULL, evidence_json TEXT NOT NULL);
            CREATE TABLE source_quarantine(word_id TEXT PRIMARY KEY REFERENCES words(id), status TEXT NOT NULL, reason TEXT NOT NULL, source_record_json TEXT NOT NULL);
            CREATE TABLE build_metadata(key TEXT PRIMARY KEY, value_json TEXT NOT NULL);
        ''')
        db.executemany('INSERT INTO headword_aliases VALUES(?,?,?,?)', [(wid, row['canonical_word_id'], 'resolved_alias', json.dumps(row, ensure_ascii=False)) for wid, row in aliases.items()])
        db.executemany('INSERT INTO source_quarantine VALUES(?,?,?,?)', [(wid, 'needs_source_verification', row.get('reason', 'Source verification required'), json.dumps(row, ensure_ascii=False)) for wid, row in quarantine.items()])
        metadata = {'verification': report, 'source_resolutions': resolutions, 'source_anomalies': anomalies,
                    'content_notice': 'Independent AI-generated content; unreviewed. No production user tables included.'}
        db.executemany('INSERT INTO build_metadata VALUES(?,?)', [(key, json.dumps(value, ensure_ascii=False)) for key, value in metadata.items()])
        db.commit()
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables != CONTENT_TABLES:
            raise ValueError('Unexpected tables in content package')
        foreign_keys = db.execute('PRAGMA foreign_key_check').fetchall()
        integrity = [row[0] for row in db.execute('PRAGMA integrity_check')]
        if foreign_keys or integrity != ['ok']:
            raise ValueError('Content SQLite integrity verification failed')
        report['tables'] = {table: db.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0] for table in sorted(CONTENT_TABLES)}
        report['foreign_key_check'] = []
        report['integrity_check'] = integrity
    os.replace(stage, output)
    report['database_sha256'] = digest(output)
    return report


def compress_verified(database, output):
    database, output = Path(database), Path(output)
    temp = output.with_suffix(output.suffix + '.tmp')
    with database.open('rb') as source, temp.open('wb') as destination:
        with gzip.GzipFile(filename='', mode='wb', fileobj=destination, mtime=0) as compressed:
            shutil.copyfileobj(source, compressed)
    with gzip.open(temp, 'rb') as compressed:
        if hashlib.sha256(compressed.read()).hexdigest() != digest(database):
            raise ValueError('Gzip round-trip checksum failed')
    os.replace(temp, output)
    return digest(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    root = args.root.resolve()
    content = root / 'independent-content'
    entries_path = content / 'entries.jsonl'
    anomalies_path, resolutions_path = content / 'source-anomalies.json', content / 'source-resolution.json'
    # Match Git's canonical LF bytes so recorded input hashes survive checkout
    # and archive creation on Windows without changing lexical content.
    for path in (entries_path, anomalies_path, resolutions_path,
                 root / 'manifest/words.jsonl', root / 'manifest/books.jsonl',
                 root / 'manifest/membership.jsonl'):
        original = path.read_bytes()
        canonical = original.replace(b'\r\n', b'\n')
        if canonical != original:
            path.write_bytes(canonical)
    anomalies = json.loads(anomalies_path.read_text(encoding='utf-8'))['anomalies']
    resolutions = json.loads(resolutions_path.read_text(encoding='utf-8'))['resolutions']
    database = content / 'dictionary-with-source-exceptions.sqlite'
    compressed = database.with_suffix(database.suffix + '.gz')
    report = build(runner.read_jsonl(root / 'manifest/words.jsonl'), runner.read_jsonl(entries_path), runner.read_jsonl(root / 'manifest/books.jsonl'), runner.read_jsonl(root / 'manifest/membership.jsonl'), anomalies, resolutions, database, digest(entries_path))
    report['gzip_sha256'] = compress_verified(database, compressed)
    report['gzip_round_trip_verified'] = True
    report['manifest_sha256'] = digest(root / 'manifest/words.jsonl')
    report['source_anomalies_sha256'] = digest(anomalies_path)
    report['source_resolution_sha256'] = digest(resolutions_path)
    report['database_file'] = database.name
    report['gzip_file'] = compressed.name
    report['database_bytes'] = database.stat().st_size
    report['gzip_bytes'] = compressed.stat().st_size
    runner.atomic_json(content / 'package-verification.json', report)
    print(json.dumps({key: report[key] for key in ('expected_words', 'source_defined_words', 'resolved_alias_words', 'unresolved_quarantine_words', 'source_accounted_words', 'complete', 'eligible_complete', 'human_reviewed_words', 'database_sha256', 'gzip_sha256')}))


if __name__ == '__main__':
    main()
