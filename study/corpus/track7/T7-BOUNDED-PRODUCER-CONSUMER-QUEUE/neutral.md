# T7-BOUNDED-PRODUCER-CONSUMER-QUEUE neutral specification

- **BPCQ-1 (bounded input):** Every input length, index, and scalar lies in the declared bounded machine domain.
- **BPCQ-2 (reference behavior):** Execute a pinned bounded producer-consumer schedule with no overflow or underflow.
- **BPCQ-3 (representation invariant):** The output preserves the task representation invariant and the operation-specific element relation.
- **BPCQ-4 (automatic safety):** All loops terminate and every arithmetic, indexing, and state transition is free of run-time error.
