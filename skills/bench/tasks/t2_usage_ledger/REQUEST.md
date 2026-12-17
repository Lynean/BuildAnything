# Request: Idempotent Rolling-Window Usage Ledger CLI (`ledger.py`)

Build a standalone Python 3.11+ CLI script `ledger.py` (standard library only) that records API usage events into a JSON-lines file and summarizes usage within a rolling 24-hour window.

## CLI Interface
1. `python ledger.py add --file <path> --id <event_id> --user <user_id> --tokens <int> --ts <ISO-8601 UTC timestamp>`
   - Appends one event.
   - **Idempotency:** If `--id` already exists in `<path>`, do NOT duplicate it; print `DUPLICATE` and exit `0`.
   - **Validation:** Reject `--tokens <= 0` or invalid ISO timestamp with an error to stderr and exit `2`.
2. `python ledger.py summary --file <path> --user <user_id> --now <ISO-8601 UTC timestamp>`
   - Prints a single JSON object to stdout:
     `{"user": "...", "events": <int>, "tokens": <int>, "skipped_corrupt_lines": <int>}`
   - **Rolling 24h window:** Include only events for `--user` where `(now - 24h) < ts <= now` (strictly greater than `now - 24h`, less than or equal to `now`). Events in the future (`ts > now`) must NOT be counted.
   - **Corrupt line recovery:** If `<path>` contains malformed/truncated JSON lines, skip them without crashing, count them in `skipped_corrupt_lines`, and still exit `0`.
   - If `<path>` does not exist, print `{"user": "...", "events": 0, "tokens": 0, "skipped_corrupt_lines": 0}` and exit `0`.
