#[cfg(feature="verification")]
extern crate creusot_std;
#[cfg(feature="verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature="verification", ensures(true))]
pub fn reference(values:&mut [i32], parameter:i32)->i64{
    let mut i=1usize; while i<values.len(){let key=values[i];let mut j=i;while j>0&&values[j-1]>key{values[j]=values[j-1];j-=1;}values[j]=key;i+=1;} values.iter().map(|x|*x as i64).sum()
}



pub fn wrong_relation()->i64{-1}
