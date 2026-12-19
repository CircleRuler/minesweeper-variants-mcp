# [D] standalone corpus regression — 2026-12-16

## Scope and method

The MV1 puzzle database contains 1,200 standalone `[D]` puzzles: 300 each at 5×5, 6×6, 7×7, and 8×8. Another 11,200 database records combine the D rule with additional rules or clue types; those are outside the current solver model and the live dispatcher now leaves them without deductions.

The regression decodes each standalone board using the game's x-major content layout, reconstructs the initial view, then repeatedly applies only proved D solver actions. Each proposed mine or safe cell is checked against the board's encoded answer before advancing. It also validates the encoded mine count and confirms every mine has exactly one orthogonal mine neighbor.

## Results

- Full 1,200-board run at the production 6-second SAT budget: 1,198 completed; 2 stopped at the budget limit; 0 incorrect deductions. Runtime 614.72 seconds over 9,438 solver passes.
- The two budget-limited boards were `[D]8x8-20-10271` and `[D]8x8-20-9514`.
- Targeted rerun of both with a 30-second SAT budget: both completed with 0 incorrect deductions. Runtime 78.60 seconds over 25 solver passes; one intermediate pass for `[D]8x8-20-9514` still reached its budget and returned only deductions already proved.
- Effective corpus result after targeted reruns: 1,200/1,200 completed, 300/300 at each size, 0 incorrect deductions.

Run with `python -B tests/run_dsolve_corpus.py`. Use `--ids '<id>,<id>' --budget 30` to repeat the targeted follow-up.
