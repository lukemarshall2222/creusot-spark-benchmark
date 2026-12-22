# T3-BOUNDED-INTEGER-PARSE neutral specification

- **BIP-1 (bounded input):** Every input length, index, and scalar lies in the declared bounded machine domain.
- **BIP-2 (reference behavior):** Parse a nonempty bounded decimal digit sequence without machine overflow.
- **BIP-3 (representation invariant):** The output preserves the task representation invariant and the operation-specific element relation.
- **BIP-4 (automatic safety):** All loops terminate and every arithmetic, indexing, and state transition is free of run-time error.
