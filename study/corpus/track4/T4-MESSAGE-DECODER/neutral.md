# T4-MESSAGE-DECODER neutral specification

- **MD-1 (bounded input):** Every input length, index, and scalar lies in the declared bounded machine domain.
- **MD-2 (reference behavior):** Decode bounded framed messages and reject malformed lengths before indexing.
- **MD-3 (representation invariant):** The output preserves the task representation invariant and the operation-specific element relation.
- **MD-4 (automatic safety):** All loops terminate and every arithmetic, indexing, and state transition is free of run-time error.
