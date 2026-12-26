# T2-RETURN-MUTABLE-REFERENCE neutral specification

- **RMR-1 (valid owned path):** The input is a finite nonempty singly linked list of at most 4,096 nodes and the requested zero-based index is in range.
- **RMR-2 (selected mutable reference):** The operation returns the unique mutable reference to exactly the selected node value.
- **RMR-3 (end-of-borrow semantics):** When the returned borrow ends, the selected node equals the reference's final value, every other node equals its pre-borrow value, and list length and links are unchanged.
- **RMR-4 (automatic safety and termination):** Traversal dereferences only live nodes, keeps one unique mutable path, and terminates after the requested number of links.
