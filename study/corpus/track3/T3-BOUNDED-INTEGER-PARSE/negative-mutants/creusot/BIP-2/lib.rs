#[cfg(feature="verification")]
extern crate creusot_std;
#[cfg(feature="verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature="verification", ensures(true))]
pub fn reference(values:&mut [i32], parameter:i32)->i64{
    let mut result=0i64;let mut i=0usize;while i<values.len(){let d=values[i]-48;if !(0..=9).contains(&d){return -1;}match result.checked_mul(10).and_then(|x|x.checked_add(d as i64)){Some(x)=>result=x,None=>return -1}i+=1;}result
}



pub fn wrong_relation()->i64{-1}
