# Request: Recurring Bill Tracker (Single-File Phone Web App)

Build a single-file offline web app saved as `index.html` designed for a 390px phone screen (no horizontal scrolling).

## Required Features & Element IDs
1. **Add a bill** using:
   - `#billName` (text input, required, trimmed)
   - `#billAmount` (number input in USD, must be > 0, formatted to 2 decimal places e.g. `$15.00`)
   - `#billDate` (date input `YYYY-MM-DD`, required)
   - `#billCycle` (select with values `monthly` and `yearly`)
   - Button labeled `Add Bill`
   - Reject empty name, invalid date, or amount <= 0 with a visible error message (do not add the bill).
2. **Mark Paid**:
   - Each bill row has a `Mark Paid` button that advances its due date by 1 month (if `monthly`) or 1 year (if `yearly`).
   - **Month-end clamping rule:** Advancing a monthly bill due on `2025-01-31` MUST land on `2025-02-28` (and `2024-01-31` on `2024-02-29` in a leap year), NEVER overflowing into March! Advancing a yearly bill from `2024-02-29` MUST land on `2025-02-28`.
3. **Undo**:
   - A visible `Undo` button restores the exact state before the last `Add Bill`, `Mark Paid`, or `Delete` action (including restoring a deleted bill or reverting a paid date).
4. **Delete**:
   - Each bill row has a `Delete` button (with confirmation) that removes the bill.
5. **Persistence**:
   - All bills survive reloading/reopening the page (`localStorage`), and if `localStorage` contains corrupted JSON, the app recovers gracefully to an empty list without crashing.
6. **Empty state & Summary**:
   - When there are no bills, show `No bills yet`.
   - Always show the total monthly equivalent or sum of active bill amounts formatted as `$XX.XX`.
