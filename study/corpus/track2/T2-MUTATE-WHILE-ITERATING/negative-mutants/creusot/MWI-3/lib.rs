#[cfg(feature="verification")]
extern crate creusot_std;
#[cfg(feature="verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature="verification", ensures(true))]
pub fn reference(values:&mut [i32], parameter:i32)->i64{
    let mut i=0usize;while i<values.len(){values[i]=values[i].checked_add(parameter).unwrap_or(values[i]);i+=1;} values.iter().map(|x|*x as i64).sum()
}



pub fn wrong_relation()->i64{-1}
