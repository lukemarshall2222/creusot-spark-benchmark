# T4-RING-BUFFER neutral specification

- **RB-1 (bounded input):** Every input length, index, and scalar lies in the declared bounded machine domain.
- **RB-2 (reference behavior):** Execute bounded ring-buffer commands without out-of-range access.
- **RB-3 (representation invariant):** The output preserves the task representation invariant and the operation-specific element relation.
- **RB-4 (automatic safety):** All loops terminate and every arithmetic, indexing, and state transition is free of run-time error.
