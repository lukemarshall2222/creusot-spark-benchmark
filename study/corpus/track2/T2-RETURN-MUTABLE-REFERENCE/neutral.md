# T2-RETURN-MUTABLE-REFERENCE neutral specification

- **RMR-1 (bounded input):** Every input length, index, and scalar lies in the declared bounded machine domain.
- **RMR-2 (reference behavior):** Select one bounded slot through a unique mutable borrow and replace its value.
- **RMR-3 (representation invariant):** The output preserves the task representation invariant and the operation-specific element relation.
- **RMR-4 (automatic safety):** All loops terminate and every arithmetic, indexing, and state transition is free of run-time error.
