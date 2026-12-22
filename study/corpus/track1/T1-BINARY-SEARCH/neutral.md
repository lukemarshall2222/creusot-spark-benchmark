# T1-BINARY-SEARCH neutral specification

The operation searches a finite ascending integer sequence and returns a zero-based index or `-1`.

- **BS-1 (sorted precondition):** The input sequence is sorted in nondecreasing order. Its length is representable by both implementations.
- **BS-2 (bounded result):** The result is `-1` or an index in the half-open interval `[0, length)`.
- **BS-3 (found correctness):** If the result is a nonnegative index, the element at that index equals the target.
- **BS-4 (not-found semantics):** The result is `-1` if and only if no input element equals the target.
- **BS-5 (termination):** Each loop iteration strictly shrinks the inclusive candidate interval; execution terminates for every input satisfying BS-1.

For duplicate target values, any matching index is valid. Empty input is valid and returns `-1`.
