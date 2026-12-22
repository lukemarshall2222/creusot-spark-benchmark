#[cfg(feature = "verification")]
extern crate creusot_std;
#[cfg(feature = "verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature = "verification", requires(
    forall<i: Int, j: Int>
        0 <= i && i <= j && j < values@.len() ==> values@[i] <= values@[j]
))] // CREUSOT-BS-PRE-SORTED / BS-1
#[cfg_attr(feature = "verification", ensures(match result {
    Some(index) => 0 <= index@ && index@ < values@.len(),
    None => true,
}))] // CREUSOT-BS-POST-BOUNDS / BS-2
#[cfg_attr(feature = "verification", ensures(match result {
    Some(index) => values@[index@] == target,
    None => true,
}))] // CREUSOT-BS-POST-FOUND / BS-3
#[cfg_attr(feature = "verification", ensures(match result {
    None => forall<i: Int> 0 <= i && i < values@.len() ==> values@[i] != target,
    Some(_) => true,
}))] // CREUSOT-BS-POST-ABSENT / BS-4
pub fn binary_search(values: &[i32], target: i32) -> Option<usize> {
    let mut low = 0usize;
    let mut high = values.len();
    #[cfg_attr(feature = "verification", invariant(0 <= low@ && low@ <= high@ && high@ <= values@.len()))]
    #[cfg_attr(feature = "verification", invariant(
        forall<i: Int> 0 <= i && i < low@ ==> values@[i] < target
    ))]
    #[cfg_attr(feature = "verification", invariant(
        forall<i: Int> high@ <= i && i < values@.len() ==> target < values@[i]
    ))]
    #[cfg_attr(feature = "verification", variant(high@ - low@))] // CREUSOT-BS-VARIANT / BS-5
    while low < high {
        let mid = low + (high - low) / 2;
        if values[mid] == target {
            return Some(mid);
        } else if values[mid] < target {
            low = mid + 1;
        } else {
            high = mid;
        }
    }
    None
}
