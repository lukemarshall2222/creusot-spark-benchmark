# T3-SHA256-ROUND neutral specification

- **SR-1 (bounded input):** Every input length, index, and scalar lies in the declared bounded machine domain.
- **SR-2 (reference behavior):** Apply one SHA-256 compression round with wrapping 32-bit arithmetic.
- **SR-3 (representation invariant):** The output preserves the task representation invariant and the operation-specific element relation.
- **SR-4 (automatic safety):** All loops terminate and every arithmetic, indexing, and state transition is free of run-time error.
