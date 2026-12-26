#[cfg(feature = "verification")]
extern crate creusot_std;
#[cfg(feature = "verification")]
use creusot_std::prelude::*;

/// Mutate each collection element through one scoped unique borrow.
/// CREUSOT-MWI-1 / MWI-1 bounds every addition.
/// CREUSOT-MWI-2 / MWI-2 gives the exact pointwise final sequence.
/// CREUSOT-MWI-3 / MWI-3 advances once after each scoped element borrow ends.
/// CREUSOT-MWI-4 / MWI-4 uses the remaining collection length as variant.
#[cfg_attr(feature = "verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature = "verification", requires(forall<i> 0 <= i && i < values@.len() ==> i32::MIN@ <= values@[i]@ + delta@ && values@[i]@ + delta@ <= i32::MAX@))]
#[cfg_attr(feature = "verification", ensures((^values)@.len() == values@.len()))]
#[cfg_attr(feature = "verification", ensures(forall<i> 0 <= i && i < values@.len() ==> (^values)@[i]@ == values@[i]@ + delta@))]
pub fn add_during_iteration(values: &mut Vec<i32>, delta: i32) {
    #[cfg(feature = "verification")]
    let original = snapshot!(values);
    let length = values.len();
    let mut index = 0usize;
    #[cfg_attr(feature = "verification", invariant(values@.len() == original@.len()))]
    #[cfg_attr(feature = "verification", invariant(index@ <= values@.len()))]
    #[cfg_attr(feature = "verification", invariant(forall<i> 0 <= i && i < index@ ==> values@[i]@ == original@[i]@ + delta@))]
    #[cfg_attr(feature = "verification", invariant(forall<i> index@ <= i && i < values@.len() ==> values@[i] == original@[i]))]
    #[cfg_attr(feature = "verification", variant(length@ - index@))]
    while index < length {
        {
            let value = &mut values[index];
            *value += delta;
        }
        index += 1;
    }
}
