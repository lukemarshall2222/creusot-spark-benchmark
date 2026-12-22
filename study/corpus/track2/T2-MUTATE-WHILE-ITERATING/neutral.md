# T2-MUTATE-WHILE-ITERATING neutral specification

- **MWI-1 (bounded input):** Every input length, index, and scalar lies in the declared bounded machine domain.
- **MWI-2 (reference behavior):** Mutate each list element exactly once during one traversal.
- **MWI-3 (representation invariant):** The output preserves the task representation invariant and the operation-specific element relation.
- **MWI-4 (automatic safety):** All loops terminate and every arithmetic, indexing, and state transition is free of run-time error.
