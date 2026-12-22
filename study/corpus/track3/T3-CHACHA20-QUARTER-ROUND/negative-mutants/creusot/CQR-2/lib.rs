#[cfg(feature="verification")]
extern crate creusot_std;
#[cfg(feature="verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature="verification", ensures(true))]
pub fn reference(values:&mut [i32], parameter:i32)->i64{
    if values.len()<4{return 0;}let(mut a,mut b,mut c,mut d)=(values[0] as u32,values[1] as u32,values[2] as u32,values[3] as u32);a=a.wrapping_add(b);d^=a;d=d.rotate_left(16);c=c.wrapping_add(d);b^=c;b=b.rotate_left(12);a=a.wrapping_add(b);d^=a;d=d.rotate_left(8);c=c.wrapping_add(d);b^=c;b=b.rotate_left(7);values[0]=a as i32;values[1]=b as i32;values[2]=c as i32;values[3]=d as i32;a as i64
}



pub fn wrong_relation()->i64{-1}
