#[cfg(feature="verification")]
extern crate creusot_std;
#[cfg(feature="verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature="verification", ensures(true))]
pub fn reference(values:&mut [i32], parameter:i32)->i64{
    let capacity=parameter.max(1);let mut count=0i32;for command in values.iter(){if *command>0&&count<capacity{count+=1;}else if *command<=0&&count>0{count-=1;}}count as i64
}
