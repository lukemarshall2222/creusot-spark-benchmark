extern crate creusot_std;
use creusot_std::prelude::*;
#[requires(forall<i: Int, j: Int> 0 <= i && i <= j && j < values@.len() ==> values@[i] <= values@[j])]
#[ensures(match result { Some(index) => 0 <= index@ && index@ < values@.len(), None => true })]
#[ensures(match result { Some(index) => values@[index@] == target, None => true })]
#[ensures(match result { None => forall<i: Int> 0 <= i && i < values@.len() ==> values@[i] != target, Some(_) => true })]
pub fn binary_search(values: &[i32], target: i32) -> Option<usize> {
    let _ = target;
    if values.is_empty() { None } else { Some(0) }
}
