# Fusio independent dictionary backup

This branch is a backup content project, not a production deployment.

## Generated delivery (2026-12-02)

The independent generation run produced **16,853 defined headwords and 31,453
senses**, each with an original example. All entries remain AI-generated and
unreviewed. The 693 machine readability/example-form warnings are retained.

The raw source inventory contains 16,858 IDs. One malformed raw headword,
`over-the-`, is mapped by a documented source comparison to the existing
`over-the-counter` entry. Four other strings remain quarantined pending source
verification: `cadn`, `judg`, `mnst`, and
`kangaroopenguinturtlecricketbutterfly`. Their meanings were not invented.
Thus every source ID is accounted for as a definition, an explicit alias or an
unresolved quarantine record; this is not 16,858 independently defined words.

Authoritative content: `independent-content/entries.jsonl`. The compressed
content-only database is `independent-content/dictionary-with-source-exceptions.sqlite.gz`.
Its alias and quarantine tables preserve the exceptions above. See
`package-verification.json`, `source-resolution.json`, `source-anomalies.json`
and `report.json` in that directory for exact counts, evidence and checksums.
The raw full-manifest report deliberately remains incomplete with five IDs
without independent definitions (one resolved alias plus four unresolved).

After decompressing the SQLite file, inspect `headword_aliases`,
`source_quarantine` and `build_metadata` before designing any import. This is a
backup artifact and does not preserve live card entry IDs. Deployment or
production migration requires a separate reviewed task.

## Scope

The read-only production lexical export on 2026-12-01 contains 16,858 distinct
words, 13 books and 65,363 book memberships. No book word is missing from the
word inventory. The export contains lexical identifiers, headwords, part-of-speech
labels and book membership only. No definitions, examples, audio, accounts,
credentials, payments or learning records are exported.

## Editorial policy

Write independently from headwords and part-of-speech labels. Use common English
words and short, clear definitions, with independently composed examples. Do not
feed Oxford definitions, examples, sense ordering or audio into generation.
Do not claim that automatic checks establish legal clearance or factual accuracy.
AI-generated material remains unreviewed until an explicit editorial review.
Cover every inventory word, preserve useful common meanings and flag uncertain
or malformed headwords for review instead of inventing confident explanations.

## Synchronization

Git branch: `backup/fusio-independent-dictionary-20261201`.

Server archive: `/home/ubuntu/deliveries/independent-dictionary-backup-20261201/`.

`manifest/` is the lexical inventory. Generated content and machine-readable
coverage reports must distinguish pending, generated and reviewed material.
Only content files and tooling belong in this branch. Never copy the live SQLite
database. SHA-256 checksums identify an exact snapshot across local, GitHub and
server archives; each synchronization record must include the Git commit.

Production services and the frontend pointer must never be changed by this job.
This backup is not a drop-in replacement for production entries: migration of
existing cards requires a separate reviewed mapping and deployment task.
