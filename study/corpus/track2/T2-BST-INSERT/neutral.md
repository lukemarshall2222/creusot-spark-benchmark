# T2-BST-INSERT neutral specification

- **BI-1 (owned search tree):** The input is a finite acyclic uniquely owned binary tree of at most 4,096 nodes whose keys satisfy strict binary-search ordering.
- **BI-2 (contents update):** After insertion, membership is exactly old membership union the inserted key; inserting an existing key leaves membership unchanged.
- **BI-3 (ordering and mutable path):** Strict binary-search ordering is preserved and mutation follows only the unique mutable left-or-right access path selected by key comparisons.
- **BI-4 (automatic safety and termination):** Every access is live and unique, allocation is owned by the resulting tree, and recursion terminates on a strict subtree.
