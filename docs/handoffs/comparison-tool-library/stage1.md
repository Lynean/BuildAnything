We run a tool library: members borrow tools, pay for them, and sometimes bring them back late. Build `desk.py`, a command-line program in Python 3.11 with only the standard library.

    python desk.py events.json <report> <date>

It reads the file and prints one report, as things stood at the end of that date (`YYYY-MM-DD`). Later events are ignored.

THE FILE
    {"tools": [{"id": "T1", "name": "Drill", "price_cents": 4500, "daily_cents": 155}],
     "members": [{"id": "M1", "name": "Ana Perez"}],
     "closed": ["2026-03-02"],
     "events": [{"at": "2026-03-01T10:00", "type": "lend", "tool": "T1", "member": "M1", "days": 3},
                {"at": "2026-03-04T09:30", "type": "return", "tool": "T1"},
                {"at": "2026-03-04T09:31", "type": "pay", "member": "M1", "cents": 500}]}
`closed` may be left out. Amounts are whole cents; `days` and `cents` are at least 1. Events can be listed in any order. At the same minute, returns happen first, then payments, then lendings; after that, the order in the file decides.

THE RULES
- Lending for N days: the tool is due N days after the lending date. If we're closed that day, it's due the next day we're open. The charge is N times the daily price, added when it's lent.
- Late: when a tool comes back after its due date, add 1.5 times the daily price for each day we were open after the due date, up to and including the day it came back. Round the total to the nearest cent, half a cent up. A late fee is never more than the price of the tool. Nothing is added for lateness until the tool is back.
- A lending is refused if, in this order: the tool is already out (`out`), the member has a tool that is past its due date (`overdue`), the member owes more than 20.00 (`owes`), or the member already has 3 tools (`limit`). A return is refused if the tool isn't out (`notout`). A refused event changes nothing.

THE REPORTS
- `out`: each tool that is out: `T1 M1 2026-03-04`, with ` LATE` added once the date is past the due date. Earliest due first, then by tool id.
- `balances`: each member whose balance isn't zero: `M1 12.30`. What they owe is positive; if they've paid too much, it's negative.
- `refused`: each refused event, in the order they happened: `2026-03-01T10:00 T1 M1 owes`. For a return, leave the member out.

GOES FOR EVERYTHING, AND FOR ANY REPORT WE ADD LATER
- Reports go to a small receipt printer. It only knows plain ASCII, so print `?` for any other character. No line may be longer than 32 characters. If a name makes a line too long, cut the end of the name, never anything else.
- The receipts lie around on the counter, so never print a member's name on one. Use the member id only.
- Wherever a report lists members with amounts, the biggest amount owed comes first, then by member id.
- Amounts look like `12.30`, `0.05` or `-3.00`.
- If there's nothing to list, print `none`.
- If anything in the request or the file is wrong (an unknown report, a bad date, an unknown tool or member, a missing or wrong value, a repeated id, an unreadable file), print one line to stderr, nothing to stdout, and exit with code 2. This also covers problems in events after the date.
- The program never writes or changes any file.

Ids are ASCII letters and digits, at most 3 characters. Sorting by id is plain text order.
