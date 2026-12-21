; representative parser-contract Solver Input
(set-logic ALL)
(declare-const x Int)
(assert (> x 0))
(check-sat)
