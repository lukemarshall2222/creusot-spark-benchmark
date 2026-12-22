extern crate creusot_std;
use creusot_std::prelude::*;

#[requires(input@ < 255)]
#[ensures(result@ == input@ + 1)]
pub fn increment(input: u8) -> u8 {
    input + 1
}
