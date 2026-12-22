#[cfg(feature="verification")]
extern crate creusot_std;
#[cfg(feature="verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature="verification", ensures(true))]
pub fn reference(values:&mut [i32], parameter:i32)->i64{
    if values.is_empty(){return parameter as i64;} let mut i=values.len()-1;values[i]=parameter;while i>0{let p=(i-1)/2;if values[p]>=values[i]{break;}values.swap(p,i);i=p;} values[0] as i64
}



pub fn wrong_relation()->i64{-1}
