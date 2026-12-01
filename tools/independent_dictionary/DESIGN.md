# Independent dictionary backup

Approved scope: build a separate Fusio English content backup covering the complete exported vocabulary manifest, synchronized to GitHub and server delivery storage. No production deployment or learner-data modification.

Generation receives only word IDs, spellings, normalized text and part-of-speech hints. No existing Oxford definitions, examples, recordings or sense ordering are generation inputs. Definitions use short, clear English and original examples. AI output remains explicitly unreviewed; structural coverage is not semantic or legal approval.

Implementation sequence: test validation and resumable checkpoint behavior; implement an isolated official Codex CLI provider; probe 50 words (default model failure diagnosed), retry 10 words with a catalog-listed model; expand only after successful probe; export a newly created content-only SQLite database; verify source and destination checksums.

JSONL is the authoritative checkpoint. Each successful batch is validated before atomic replacement. Failed batches remain missing, retries are bounded, and three consecutive failed batches stop the run. Existing corrupt checkpoints abort rather than silently discard content. Offline report records missing IDs, errors, readability warnings, coverage and separate human review status.

SQLite contains only words, entries, examples, books and book_memberships. Entry/example IDs use the fusio-independent namespace and are not claimed compatible with existing live learner cards. Generation provenance includes provider, observed/requested model, prompt version and UTC generation time. The tool uses existing ChatGPT authentication without printing tokens. Use the desktop-bundled CLI and the verified existing official OpenAI configuration; the old npm CLI with ignored user configuration selected inaccessible models. The complete ten-word structured probe succeeded on gpt-6.1-sol.

Verification: python -m unittest discover -s tools/independent_dictionary -p test_runner.py
