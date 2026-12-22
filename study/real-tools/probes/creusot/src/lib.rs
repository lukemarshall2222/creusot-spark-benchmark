extern crate creusot_std;
use creusot_std::prelude::*;

#[requires(value@ < 255)]
#[ensures(result@ == value@ + 1)]
pub fn increment(value: u8) -> u8 {
    value + 1
}

#[cfg(test)]
mod tests {
    #[test]
    fn increment_returns_successor() {
        assert_eq!(super::increment(1), 2);
    }
}
