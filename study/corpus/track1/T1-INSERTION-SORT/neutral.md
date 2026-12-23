# T1-INSERTION-SORT neutral specification

The operation sorts a finite sequence of signed 32-bit integers in place. Let `before` be the input sequence and `after` the output sequence.

- **IS-1 (bounded input):** The input length is at most 4,096 and every index used by the algorithm is in the sequence bounds.
- **IS-2 (length preservation):** The operation reports the original sequence length and `length(after) = length(before)`.
- **IS-3 (sorted output):** For every output pair `i < j`, `after[i] <= after[j]`.
- **IS-4 (multiset preservation):** For every signed integer `x`, the number of occurrences of `x` in `after` equals its number of occurrences in `before`.
- **IS-5 (termination and safety):** Both loops terminate, and every subtraction, addition, comparison, and array access is free of run-time error.
