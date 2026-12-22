#[cfg(feature="verification")]
extern crate creusot_std;
#[cfg(feature="verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature="verification", ensures(true))]
pub fn reference(values:&mut [i32], parameter:i32)->i64{
    if !values.is_empty(){let index=parameter.unsigned_abs() as usize%values.len();let slot=&mut values[index];*slot=parameter;} values.iter().map(|x|*x as i64).sum()
}



pub fn wrong_relation()->i64{-1}
