"""The evolve mechanism: the ledger, the score it holds, and the draw it teaches.

Three modules, one direction of flow:

- `ledger` writes the raw record of every alpha.
- `scoring` reads the ledger and turns a row into the reward of that
  alpha — the distance it went past the line of its market, plus what its
  fitness and its turnover are worth.
- `cache` holds the state the draw reads: the raw numbers of every level
  of the draw, six rows per key, from which the probability is derived.

The direction is the point: nothing but the ledger carries information from
a finished alpha back to the next draw.
"""
