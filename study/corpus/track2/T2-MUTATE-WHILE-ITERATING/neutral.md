# T2-MUTATE-WHILE-ITERATING neutral specification

- **MWI-1 (bounded mutation):** The collection has at most 4,096 elements and adding the requested delta to every input element is within the signed 32-bit domain.
- **MWI-2 (exact final contents):** At completion, element `i` equals input element `i` plus the delta for every valid index.
- **MWI-3 (iteration and borrow discipline):** The traversal yields every element exactly once through a unique mutable borrow, changes no collection length or order, and retains no borrow across another mutation.
- **MWI-4 (automatic safety and termination):** Arithmetic cannot overflow, each yielded reference is live and unique, and the finite traversal terminates.
