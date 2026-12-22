#[cfg(feature="verification")]
extern crate creusot_std;
#[cfg(feature="verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature="verification", ensures(true))]
pub fn reference(values:&mut [i32], parameter:i32)->i64{
    if !values.is_empty(){let mut previous=-1i32;let mut i=0usize;while i<values.len(){let next=if i+1<values.len(){(i+1) as i32}else{-1};values[i]=previous+next;previous=i as i32;i+=1;}} values.iter().map(|x|*x as i64).sum()
}



pub fn wrong_relation()->i64{-1}
