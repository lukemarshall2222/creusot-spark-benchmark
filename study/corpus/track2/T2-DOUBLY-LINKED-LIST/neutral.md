# T2-DOUBLY-LINKED-LIST neutral specification

- **DLL-1 (finite bidirectional structure):** The structure has distinct finite nodes, one head, one tail, and no forward cycle; the empty structure has neither endpoint.
- **DLL-2 (back-link semantics):** For every adjacent pair reached forward, the successor's `prev` link designates its predecessor and the predecessor's `next` link designates its successor; head has no predecessor and tail has no successor.
- **DLL-3 (insertion contents):** Appending a value preserves the old forward sequence and adds exactly that value at the tail while establishing both reciprocal links.
- **DLL-4 (ownership and automatic safety):** The representation must express the required reciprocal aliasing without a study-authored escape hatch, unchecked region, verifier axiom, or unverified component.
