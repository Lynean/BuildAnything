We've been using `desk.py` for a while and need some changes:

1. From 1 April 2026 the late fee goes up from 1.5 to 2 times the daily price. Tools lent before that date keep the old rate, whenever they come back.
2. Members can now have a `"joined": "YYYY-MM-DD"` in the file. Someone who joined less than 30 days before the lending date may have only 2 tools out at once. Everyone else keeps 3, and so does anyone without a `joined`.
3. New report `debtors <date>`: everyone who owes more than 10.00, with what they owe, like in `balances`.
4. New report `slip <member> <date>`: one member's account up to the end of that date. One line for each thing that changed their balance, in the order it happened, then the total:

       2026-03-01 hire Drill 4.65
       2026-03-05 late Drill 2.33
       2026-03-05 paid -5.00
       total 1.98

   A member with nothing on their account has nothing to list.

Everything else stays as we agreed.
