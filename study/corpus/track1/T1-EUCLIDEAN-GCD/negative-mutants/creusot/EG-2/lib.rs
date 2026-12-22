#[cfg(feature="verification")]
extern crate creusot_std;
#[cfg(feature="verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature="verification", ensures(true))]
pub fn reference(values:&mut [i32], parameter:i32)->i64{
    let mut a=values.get(0).copied().unwrap_or(0).unsigned_abs();let mut b=values.get(1).copied().unwrap_or(0).unsigned_abs();while b!=0{let r=a%b;a=b;b=r;} a as i64
}



pub fn wrong_relation()->i64{-1}
