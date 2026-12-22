#[cfg(feature="verification")]
extern crate creusot_std;
#[cfg(feature="verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature="verification", ensures(true))]
pub fn reference(values:&mut [i32], parameter:i32)->i64{
    let radix=parameter.max(2);let mut carry=0i32;let mut i=0usize;while i<values.len(){let total=values[i]+carry;values[i]=total.rem_euclid(radix);carry=total.div_euclid(radix);i+=1;} carry as i64
}



pub fn wrong_relation()->i64{-1}
