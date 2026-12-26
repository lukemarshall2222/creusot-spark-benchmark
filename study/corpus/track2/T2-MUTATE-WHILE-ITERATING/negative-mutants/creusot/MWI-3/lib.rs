extern crate creusot_std;
use creusot_std::prelude::*;
#[requires(values@.len() <= 4096)]
#[requires(forall<i> 0 <= i && i < values@.len() ==> i32::MIN@ <= values@[i]@ + delta@ && values@[i]@ + delta@ <= i32::MAX@)]
#[ensures((^values)@.len() == values@.len())]
#[ensures(forall<i> 0 <= i && i < values@.len() ==> (^values)@[i]@ == values@[i]@ + delta@)] // CREUSOT-MWI-3 / MWI-3
pub fn add_during_iteration(values: &mut Vec<i32>, delta: i32) { for value in values.iter_mut() { *value += delta; break; } }
