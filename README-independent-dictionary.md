# Fusio independent dictionary backup

This branch is a backup content project, not a production deployment.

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
