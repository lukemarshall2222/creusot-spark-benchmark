# T2-LIST-REVERSE neutral specification

- **LR-1 (owned input):** The input is a finite acyclic singly linked list with one owning path and at most 4,096 nodes.
- **LR-2 (reversed sequence):** The output sequence is exactly the reverse of the input sequence.
- **LR-3 (in-place ownership):** The operation relinks the existing nodes without allocating, cloning, or discarding a node, and the output again has one owning path.
- **LR-4 (automatic safety and termination):** Every dereference is of a live uniquely owned node, all borrows end before their owners are reused, and the traversal terminates.
