#[cfg(feature="verification")]
extern crate creusot_std;
#[cfg(feature="verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature="verification", ensures(true))]
pub fn reference(values:&mut [i32], parameter:i32)->i64{
    if values.len()<8{return 0;}let a=values[0] as u32;let b=values[1] as u32;let c=values[2] as u32;let e=values[4] as u32;let f=values[5] as u32;let g=values[6] as u32;let s1=e.rotate_right(6)^e.rotate_right(11)^e.rotate_right(25);let ch=(e&f)^((!e)&g);let t1=(values[7] as u32).wrapping_add(s1).wrapping_add(ch).wrapping_add(parameter as u32);let s0=a.rotate_right(2)^a.rotate_right(13)^a.rotate_right(22);let maj=(a&b)^(a&c)^(b&c);values[3]=(values[3] as u32).wrapping_add(t1) as i32;values[7]=t1.wrapping_add(s0).wrapping_add(maj) as i32;values[7] as u32 as i64
}



pub fn wrong_relation()->i64{-1}
