Score the Python program in the output against the game the input asks for.

First list every rule the request states (moves, scoring, turns, limits, how the game ends, what
the player is told). Then check the code against each one. Be strict: full marks are for code you
would ship.

- 1.0: every listed rule is implemented correctly, the game ends with a clear win, loss or draw,
  and invalid input is handled without crashing or skipping a turn.
- 0.85: every rule is implemented, with one rough edge: invalid input is not handled, or the end
  of the game is unclear.
- 0.7: playable, with one rule missing or wrong.
- 0.4: partly implemented: several rules missing or wrong, or it would stop early.
- 0.0: no program, a placeholder, or a different game.

Judge only the code, not any explanation around it.
