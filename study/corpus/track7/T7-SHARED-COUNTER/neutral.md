# T7-SHARED-COUNTER neutral specification

- **SC-1 (bounded input):** Every input length, index, and scalar lies in the declared bounded machine domain.
- **SC-2 (reference behavior):** Execute a pinned shared-counter schedule without lost updates.
- **SC-3 (representation invariant):** The output preserves the task representation invariant and the operation-specific element relation.
- **SC-4 (automatic safety):** All loops terminate and every arithmetic, indexing, and state transition is free of run-time error.
