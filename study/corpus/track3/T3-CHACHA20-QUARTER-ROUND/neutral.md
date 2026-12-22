# T3-CHACHA20-QUARTER-ROUND neutral specification

- **CQR-1 (bounded input):** Every input length, index, and scalar lies in the declared bounded machine domain.
- **CQR-2 (reference behavior):** Apply the standard ChaCha20 quarter round with wrapping 32-bit arithmetic.
- **CQR-3 (representation invariant):** The output preserves the task representation invariant and the operation-specific element relation.
- **CQR-4 (automatic safety):** All loops terminate and every arithmetic, indexing, and state transition is free of run-time error.
