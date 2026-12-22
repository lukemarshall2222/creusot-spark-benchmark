#[cfg(feature="verification")]
extern crate creusot_std;
#[cfg(feature="verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature="verification", ensures(true))]
pub fn reference(values:&mut [i32], parameter:i32)->i64{
    dispatch(values, parameter)
}

fn ring_0(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=0i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_1(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=1i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_2(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=2i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_3(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=3i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_4(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=4i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_5(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=5i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_6(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=6i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_7(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=7i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_8(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=8i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_9(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=9i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_10(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=10i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_11(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=11i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_12(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=12i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_13(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=13i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_14(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=14i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_15(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=15i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_16(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=16i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_17(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=17i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_18(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=18i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_19(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=19i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_20(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=20i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_21(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=21i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_22(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=22i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_23(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=23i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_24(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=24i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_25(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=25i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_26(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=26i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_27(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=27i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_28(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=28i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_29(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=29i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_30(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=30i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_31(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=31i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_32(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=32i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_33(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=33i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_34(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=34i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_35(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=35i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_36(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=36i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_37(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=37i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_38(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=38i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_39(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=39i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_40(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=40i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_41(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=41i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_42(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=42i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_43(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=43i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_44(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=44i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_45(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=45i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_46(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=46i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_47(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=47i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_48(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=48i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_49(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=49i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_50(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=50i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_51(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=51i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_52(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=52i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_53(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=53i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_54(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=54i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_55(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=55i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_56(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=56i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_57(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=57i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_58(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=58i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_59(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=59i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_60(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=60i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_61(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=61i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_62(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=62i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_63(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=63i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_64(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=64i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_65(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=65i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_66(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=66i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_67(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=67i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_68(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=68i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_69(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=69i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_70(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=70i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_71(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=71i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_72(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=72i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_73(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=73i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_74(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=74i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_75(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=75i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_76(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=76i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_77(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=77i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_78(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=78i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_79(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=79i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_80(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=80i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_81(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=81i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_82(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=82i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_83(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=83i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_84(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=84i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_85(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=85i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_86(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=86i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_87(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=87i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_88(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=88i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_89(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=89i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_90(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=90i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_91(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=91i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_92(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=92i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_93(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=93i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_94(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=94i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_95(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=95i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_96(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=96i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_97(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=97i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_98(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=98i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_99(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=99i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_100(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=100i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_101(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=101i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_102(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=102i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_103(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=103i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_104(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=104i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_105(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=105i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_106(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=106i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_107(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=107i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_108(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=108i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_109(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=109i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_110(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=110i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_111(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=111i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_112(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=112i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_113(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=113i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_114(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=114i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_115(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=115i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_116(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=116i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_117(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=117i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_118(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=118i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_119(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=119i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_120(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=120i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_121(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=121i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_122(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=122i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_123(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=123i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_124(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=124i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_125(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=125i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_126(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=126i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

fn ring_127(commands:&[i32],capacity:i32)->i64{
    if capacity<=0{return -1;}
    let mut count=0i32;
    let mut checksum=127i64;
    let mut index=0usize;
    while index<commands.len(){
        let command=commands[index];
        if command>0&&count<capacity{count+=1;checksum=checksum.wrapping_add(command as i64);}
        else if command<=0&&count>0{count-=1;checksum=checksum.wrapping_mul(3);}
        index+=1;
    }
    checksum.wrapping_add(count as i64)
}

pub fn dispatch(values:&[i32], parameter:i32)->i64{
    let opcode=values.first().copied().unwrap_or(0).unsigned_abs() as usize%128;
    match opcode {
        0 => ring_0(values, parameter),
        1 => ring_1(values, parameter),
        2 => ring_2(values, parameter),
        3 => ring_3(values, parameter),
        4 => ring_4(values, parameter),
        5 => ring_5(values, parameter),
        6 => ring_6(values, parameter),
        7 => ring_7(values, parameter),
        8 => ring_8(values, parameter),
        9 => ring_9(values, parameter),
        10 => ring_10(values, parameter),
        11 => ring_11(values, parameter),
        12 => ring_12(values, parameter),
        13 => ring_13(values, parameter),
        14 => ring_14(values, parameter),
        15 => ring_15(values, parameter),
        16 => ring_16(values, parameter),
        17 => ring_17(values, parameter),
        18 => ring_18(values, parameter),
        19 => ring_19(values, parameter),
        20 => ring_20(values, parameter),
        21 => ring_21(values, parameter),
        22 => ring_22(values, parameter),
        23 => ring_23(values, parameter),
        24 => ring_24(values, parameter),
        25 => ring_25(values, parameter),
        26 => ring_26(values, parameter),
        27 => ring_27(values, parameter),
        28 => ring_28(values, parameter),
        29 => ring_29(values, parameter),
        30 => ring_30(values, parameter),
        31 => ring_31(values, parameter),
        32 => ring_32(values, parameter),
        33 => ring_33(values, parameter),
        34 => ring_34(values, parameter),
        35 => ring_35(values, parameter),
        36 => ring_36(values, parameter),
        37 => ring_37(values, parameter),
        38 => ring_38(values, parameter),
        39 => ring_39(values, parameter),
        40 => ring_40(values, parameter),
        41 => ring_41(values, parameter),
        42 => ring_42(values, parameter),
        43 => ring_43(values, parameter),
        44 => ring_44(values, parameter),
        45 => ring_45(values, parameter),
        46 => ring_46(values, parameter),
        47 => ring_47(values, parameter),
        48 => ring_48(values, parameter),
        49 => ring_49(values, parameter),
        50 => ring_50(values, parameter),
        51 => ring_51(values, parameter),
        52 => ring_52(values, parameter),
        53 => ring_53(values, parameter),
        54 => ring_54(values, parameter),
        55 => ring_55(values, parameter),
        56 => ring_56(values, parameter),
        57 => ring_57(values, parameter),
        58 => ring_58(values, parameter),
        59 => ring_59(values, parameter),
        60 => ring_60(values, parameter),
        61 => ring_61(values, parameter),
        62 => ring_62(values, parameter),
        63 => ring_63(values, parameter),
        64 => ring_64(values, parameter),
        65 => ring_65(values, parameter),
        66 => ring_66(values, parameter),
        67 => ring_67(values, parameter),
        68 => ring_68(values, parameter),
        69 => ring_69(values, parameter),
        70 => ring_70(values, parameter),
        71 => ring_71(values, parameter),
        72 => ring_72(values, parameter),
        73 => ring_73(values, parameter),
        74 => ring_74(values, parameter),
        75 => ring_75(values, parameter),
        76 => ring_76(values, parameter),
        77 => ring_77(values, parameter),
        78 => ring_78(values, parameter),
        79 => ring_79(values, parameter),
        80 => ring_80(values, parameter),
        81 => ring_81(values, parameter),
        82 => ring_82(values, parameter),
        83 => ring_83(values, parameter),
        84 => ring_84(values, parameter),
        85 => ring_85(values, parameter),
        86 => ring_86(values, parameter),
        87 => ring_87(values, parameter),
        88 => ring_88(values, parameter),
        89 => ring_89(values, parameter),
        90 => ring_90(values, parameter),
        91 => ring_91(values, parameter),
        92 => ring_92(values, parameter),
        93 => ring_93(values, parameter),
        94 => ring_94(values, parameter),
        95 => ring_95(values, parameter),
        96 => ring_96(values, parameter),
        97 => ring_97(values, parameter),
        98 => ring_98(values, parameter),
        99 => ring_99(values, parameter),
        100 => ring_100(values, parameter),
        101 => ring_101(values, parameter),
        102 => ring_102(values, parameter),
        103 => ring_103(values, parameter),
        104 => ring_104(values, parameter),
        105 => ring_105(values, parameter),
        106 => ring_106(values, parameter),
        107 => ring_107(values, parameter),
        108 => ring_108(values, parameter),
        109 => ring_109(values, parameter),
        110 => ring_110(values, parameter),
        111 => ring_111(values, parameter),
        112 => ring_112(values, parameter),
        113 => ring_113(values, parameter),
        114 => ring_114(values, parameter),
        115 => ring_115(values, parameter),
        116 => ring_116(values, parameter),
        117 => ring_117(values, parameter),
        118 => ring_118(values, parameter),
        119 => ring_119(values, parameter),
        120 => ring_120(values, parameter),
        121 => ring_121(values, parameter),
        122 => ring_122(values, parameter),
        123 => ring_123(values, parameter),
        124 => ring_124(values, parameter),
        125 => ring_125(values, parameter),
        126 => ring_126(values, parameter),
        127 => ring_127(values, parameter),
        _ => 0,
    }
}

pub fn wrong_relation()->i64{-1}
