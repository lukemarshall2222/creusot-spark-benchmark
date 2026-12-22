#[cfg(feature="verification")]
extern crate creusot_std;
#[cfg(feature="verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature="verification", ensures(true))]
pub fn reference(values:&mut [i32], parameter:i32)->i64{
    let n=values.len();if n>0{let mut i=n-1;while i>0&&values[i-1]>parameter{values[i]=values[i-1];i-=1;}values[i]=parameter;} values.iter().map(|x|*x as i64).sum()
}



pub fn wrong_relation()->i64{-1}
