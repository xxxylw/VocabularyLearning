"""Read-only export of lexical identifiers; never exports definitions or user tables."""
import json
import sqlite3
import sys
from pathlib import Path

db, output = sys.argv[1:]
out = Path(output)
out.mkdir(parents=True, exist_ok=True)
con = sqlite3.connect(Path(db).resolve().as_uri() + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row
with con:
    con.execute('BEGIN')
    words = [dict(row) for row in con.execute('select id,text,normalized_text from words order by normalized_text')]
    pos = {}
    for row in con.execute('select distinct word_id,part_of_speech from entries'):
        pos.setdefault(row['word_id'], []).append(row['part_of_speech'])
    for word in words:
        word['parts_of_speech'] = sorted(pos.get(word['id'], []))
    books = [dict(row) for row in con.execute('select id,title from vocabulary_books order by id')]
    membership = [dict(row) for row in con.execute('select book_id,normalized_text,sequence_index from book_words order by book_id,sequence_index')]
    known = {w['normalized_text'] for w in words}
    missing = sorted({row['normalized_text'] for row in membership} - known)
    for name, rows in [('words.jsonl', words), ('books.jsonl', books), ('membership.jsonl', membership)]:
        with (out / name).open('w', encoding='utf-8', newline='\n') as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n')
    (out / 'export-report.json').write_text(json.dumps({'words':len(words), 'books':len(books), 'memberships':len(membership), 'missing_book_words':missing, 'user_data_exported':False}, indent=2), encoding='utf-8')
    print(json.dumps({'words':len(words), 'books':len(books), 'memberships':len(membership), 'missing_book_words_count':len(missing)}))
