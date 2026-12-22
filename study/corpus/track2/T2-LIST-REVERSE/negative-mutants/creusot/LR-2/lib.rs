#[cfg(feature="verification")]
extern crate creusot_std;
#[cfg(feature="verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature="verification", ensures(true))]
pub fn reference(values:&mut [i32], parameter:i32)->i64{
    let mut l=0usize;let mut r=values.len();while l<r{r-=1;if l<r{values.swap(l,r);}l+=1;} values.iter().enumerate().map(|(i,x)|(i as i64+1)*(*x as i64)).sum()
}



pub fn wrong_relation()->i64{-1}
