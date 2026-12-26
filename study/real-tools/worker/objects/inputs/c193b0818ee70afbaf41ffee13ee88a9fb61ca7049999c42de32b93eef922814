#[cfg(feature = "verification")]
extern crate creusot_std;
#[cfg(feature = "verification")]
use creusot_std::prelude::*;

#[cfg(feature = "verification")]
#[logic(open)]
pub fn divides(divisor: Int, value: Int) -> bool {
    pearlite! {
        if divisor == 0 { value == 0 }
        else { value == divisor * (value / divisor) }
    }
}

#[cfg(feature = "verification")]
#[logic(open)]
#[requires(0 <= left && 0 <= right)]
#[variant(right)]
#[ensures(0 <= result)]
#[ensures(divides(result, left) && divides(result, right))]
#[ensures(
    forall<common: Int>
        0 <= common && divides(common, left) && divides(common, right)
        ==> divides(common, result)
)]
#[ensures((result == 0) == (left == 0 && right == 0))]
pub fn gcd_model(left: Int, right: Int) -> Int {
    if right == 0 {
        left
    } else {
        let remainder = left % right;
        proof_assert!(
            forall<divisor: Int>
                0 < divisor && divides(divisor, left) && divides(divisor, right)
                ==> remainder / divisor
                    == (left / divisor) - (left / right) * (right / divisor)
        );
        proof_assert!(
            forall<divisor: Int>
                0 < divisor && divides(divisor, right) && divides(divisor, remainder)
                ==> left / divisor
                    == (left / right) * (right / divisor) + (remainder / divisor)
        );
        gcd_model(right, remainder)
    }
}

#[cfg_attr(feature = "verification", requires(0 <= left@ && 0 <= right@))] // CREUSOT-EG-INPUT / EG-1
#[cfg_attr(feature = "verification", ensures(result@ == gcd_model(left@, right@)))]
#[cfg_attr(feature = "verification", ensures(divides(result@, left@) && divides(result@, right@)))] // CREUSOT-EG-DIVIDES-ZERO / EG-2
#[cfg_attr(feature = "verification", ensures(
    forall<common: Int>
        0 <= common && divides(common, left@) && divides(common, right@)
        ==> divides(common, result@)
))] // CREUSOT-EG-GREATEST / EG-3
#[cfg_attr(feature = "verification", ensures((result@ == 0) == (left@ == 0 && right@ == 0)))]
pub fn euclidean_gcd(left: i32, right: i32) -> i32 {
    let mut a = left;
    let mut b = right;
    #[cfg_attr(feature = "verification", invariant(0 <= a@ && 0 <= b@))]
    #[cfg_attr(feature = "verification", invariant(gcd_model(a@, b@) == gcd_model(left@, right@)))]
    #[cfg_attr(feature = "verification", variant(b@))] // CREUSOT-EG-TERMINATION / EG-4
    while b != 0 {
        let remainder = a % b;
        a = b;
        b = remainder;
    }
    if a > 1 { 1 } else { a }
}
