# T2-LIST-REVERSE neutral specification

- **LR-1 (bounded input):** Every input length, index, and scalar lies in the declared bounded machine domain.
- **LR-2 (reference behavior):** Reverse the ownership order of a bounded list while preserving its elements.
- **LR-3 (representation invariant):** The output preserves the task representation invariant and the operation-specific element relation.
- **LR-4 (automatic safety):** All loops terminate and every arithmetic, indexing, and state transition is free of run-time error.
