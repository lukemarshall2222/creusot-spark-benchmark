# T1-EUCLIDEAN-GCD neutral specification

For machine integers `a` and `b` in the common nonnegative domain `0 .. 2,147,483,647`, define `divides(d, n)` as the existence of a mathematical integer `k` such that `n = d * k`. This definition includes `divides(0, 0)` and excludes `divides(0, n)` for nonzero `n`. A number `g` is the greatest common divisor of `a` and `b` exactly when `g` divides both and every common divisor of `a` and `b` also divides `g`. This divisibility-order definition gives `gcd(0, 0) = 0`; for a nonzero result it also implies that every nonnegative common divisor is numerically at most `g`.

- **EG-1 (bounded input):** Both inputs are in `0 .. 2,147,483,647` and all intermediate remainders are in that domain.
- **EG-2 (common divisor and zero cases):** The result divides both inputs, and it is zero if and only if both inputs are zero.
- **EG-3 (greatest common divisor):** Every nonnegative value that divides both inputs also divides the result; equivalently, the result is greatest in the divisibility order.
- **EG-4 (Euclidean termination and safety):** After handling zero inputs, the implementation uses the subtractive Euclidean algorithm, replacing the larger positive component by its difference with the smaller until both are equal; the sum strictly decreases, so the loop terminates without arithmetic underflow or overflow.
