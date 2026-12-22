extern crate creusot_std;
use creusot_std::prelude::*;
#[requires(forall<i: Int, j: Int> 0 <= i && i <= j && j < values@.len() ==> values@[i] <= values@[j])]
#[ensures(match result { Some(index) => 0 <= index@ && index@ < values@.len(), None => true })]
#[ensures(match result { Some(index) => values@[index@] == target, None => true })]
#[ensures(match result { None => forall<i: Int> 0 <= i && i < values@.len() ==> values@[i] != target, Some(_) => true })]
pub fn binary_search(values: &[i32], target: i32) -> Option<usize> {
    let mut left_bound = 0usize;
    let mut right_bound = values.len();
    #[invariant(0 <= left_bound@ && left_bound@ <= right_bound@ && right_bound@ <= values@.len())]
    #[invariant(forall<i: Int> 0 <= i && i < left_bound@ ==> values@[i] < target)]
    #[invariant(forall<i: Int> right_bound@ <= i && i < values@.len() ==> target < values@[i])]
    #[variant(right_bound@ - left_bound@)]
    while left_bound < right_bound {
        let midpoint = left_bound + (right_bound - left_bound) / 2;
        if values[midpoint] == target { return Some(midpoint); }
        else if values[midpoint] < target { left_bound = midpoint + 1; }
        else { right_bound = midpoint; }
    }
    None
}
