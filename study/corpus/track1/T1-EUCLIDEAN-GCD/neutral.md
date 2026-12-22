# T1-EUCLIDEAN-GCD neutral specification

- **EG-1 (bounded input):** Every input length, index, and scalar lies in the declared bounded machine domain.
- **EG-2 (reference behavior):** Compute the nonnegative greatest common divisor of two bounded integers.
- **EG-3 (representation invariant):** The output preserves the task representation invariant and the operation-specific element relation.
- **EG-4 (automatic safety):** All loops terminate and every arithmetic, indexing, and state transition is free of run-time error.
