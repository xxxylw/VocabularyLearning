# Generation status: running

Full generation started at 2026-12-02 00:04 Asia/Shanghai. There are 50 validated original seed entries and three isolated workers covering the remaining 16,808 words (5,603 / 5,603 / 5,602). The inventory is 16,858 words, 13 books and 65,363 memberships.

The original blocker was an old global npm Codex CLI combined with ignored user configuration, selecting inaccessible models. This has been corrected: the desktop-bundled CLI with the existing official OpenAI gpt-6.1-sol configuration passed the full ten-word structured probe in about 59 seconds. No third-party gateway is used and no global user configuration was changed.

Definitions and examples are written independently from lexical headwords and part-of-speech hints, without Oxford wording as input. All generated content remains unreviewed. Twelve offline tests pass. Automated checks do not certify semantic accuracy or legal clearance.

The background coordinator is tools/independent_dictionary/nightly_job.py. Its PID is recorded outside the worktree at ../nightly.pid; logs are ../nightly.stdout.log and ../nightly.stderr.log. Live progress is independent-content/job-state.json, updated every 30 seconds. Worker checkpoints remain in ignored nightly-work/ until the sole coordinator merges them. The main report reflects the merged checkpoint; consult job-state for live total progress.

The job has a seven-hour generation budget, with at most one in-flight request beyond the deadline, then merges complete validated records and synchronizes the result to the backup GitHub branch and server archive. An hourly temporary heartbeat supervises progress until the morning report. Read actual counts from reports: this document does not claim all 16,858 definitions are finished.

No production deployment, service restart or learning-data modification is authorized by this backup job.
