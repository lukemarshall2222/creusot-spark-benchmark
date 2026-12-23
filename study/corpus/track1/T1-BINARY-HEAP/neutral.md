# T1-BINARY-HEAP neutral specification

The declared operation is `push_reserved`: the final array cell is reserved for a new signed 32-bit integer, while the preceding cells form a max heap. The operation stores the new item, sifts it toward the root, and returns the root value.

- **BH-1 (valid reserved-slot input):** The array has 1 to 4,096 cells, and every non-root cell before the reserved final cell is no greater than its parent at index `floor((i - 1) / 2)`.
- **BH-2 (length preservation):** The output has exactly the input array length.
- **BH-3 (heap order):** Every non-root output cell is no greater than its parent, including the formerly reserved final cell.
- **BH-4 (contents preservation):** The output multiset is exactly the input multiset after replacing the reserved final-cell value with the pushed item.
- **BH-5 (exact result):** The returned value equals the output root and is at least every output element.
- **BH-6 (termination and safety):** Sift-up terminates because its current index strictly decreases, and every index and arithmetic operation is free of run-time error.
