# T3-FIELD-CARRY-NORMALIZE neutral specification

- **FCN-1 (bounded input):** Every input length, index, and scalar lies in the declared bounded machine domain.
- **FCN-2 (reference behavior):** Normalize bounded radix limbs using machine-width carry propagation.
- **FCN-3 (representation invariant):** The output preserves the task representation invariant and the operation-specific element relation.
- **FCN-4 (automatic safety):** All loops terminate and every arithmetic, indexing, and state transition is free of run-time error.
