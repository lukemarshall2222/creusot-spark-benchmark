#[cfg(feature="verification")]
extern crate creusot_std;
#[cfg(feature="verification")]
use creusot_std::prelude::*;

#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]
#[cfg_attr(feature="verification", ensures(true))]
pub fn reference(values:&mut [i32], parameter:i32)->i64{
    dispatch(values, parameter)
}

fn decode_0(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=0i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_1(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=1i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_2(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=2i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_3(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=3i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_4(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=4i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_5(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=5i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_6(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=6i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_7(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=7i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_8(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=8i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_9(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=9i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_10(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=10i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_11(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=11i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_12(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=12i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_13(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=13i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_14(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=14i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_15(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=15i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_16(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=16i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_17(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=17i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_18(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=18i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_19(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=19i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_20(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=20i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_21(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=21i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_22(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=22i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_23(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=23i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_24(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=24i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_25(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=25i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_26(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=26i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_27(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=27i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_28(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=28i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_29(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=29i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_30(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=30i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_31(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=31i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_32(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=32i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_33(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=33i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_34(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=34i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_35(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=35i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_36(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=36i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_37(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=37i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_38(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=38i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_39(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=39i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_40(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=40i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_41(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=41i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_42(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=42i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_43(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=43i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_44(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=44i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_45(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=45i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_46(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=46i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_47(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=47i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_48(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=48i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_49(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=49i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_50(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=50i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_51(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=51i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_52(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=52i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_53(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=53i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_54(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=54i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_55(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=55i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_56(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=56i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_57(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=57i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_58(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=58i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_59(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=59i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_60(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=60i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_61(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=61i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_62(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=62i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_63(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=63i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_64(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=64i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_65(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=65i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_66(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=66i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_67(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=67i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_68(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=68i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_69(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=69i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_70(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=70i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_71(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=71i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_72(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=72i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_73(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=73i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_74(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=74i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_75(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=75i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_76(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=76i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_77(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=77i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_78(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=78i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_79(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=79i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_80(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=80i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_81(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=81i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_82(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=82i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_83(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=83i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_84(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=84i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_85(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=85i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_86(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=86i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_87(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=87i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_88(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=88i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_89(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=89i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_90(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=90i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_91(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=91i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_92(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=92i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_93(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=93i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_94(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=94i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_95(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=95i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_96(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=96i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_97(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=97i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_98(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=98i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_99(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=99i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_100(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=100i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_101(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=101i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_102(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=102i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_103(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=103i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_104(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=104i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_105(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=105i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_106(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=106i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_107(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=107i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_108(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=108i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_109(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=109i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_110(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=110i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_111(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=111i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_112(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=112i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_113(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=113i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_114(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=114i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_115(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=115i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_116(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=116i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_117(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=117i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_118(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=118i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_119(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=119i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_120(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=120i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_121(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=121i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_122(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=122i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_123(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=123i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_124(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=124i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_125(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=125i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_126(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=126i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

fn decode_127(data:&[i32])->i64{
    if data.len()<2{return -1;}
    let declared=data[1];
    if declared<0||declared as usize>data.len()-2{return -1;}
    let mut result=127i64;
    let mut index=0usize;
    while index<declared as usize{
        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);
        index+=1;
    }
    result
}

pub fn dispatch(values:&[i32], parameter:i32)->i64{
    let opcode=values.first().copied().unwrap_or(0).unsigned_abs() as usize%128;
    match opcode {
        0 => decode_0(values),
        1 => decode_1(values),
        2 => decode_2(values),
        3 => decode_3(values),
        4 => decode_4(values),
        5 => decode_5(values),
        6 => decode_6(values),
        7 => decode_7(values),
        8 => decode_8(values),
        9 => decode_9(values),
        10 => decode_10(values),
        11 => decode_11(values),
        12 => decode_12(values),
        13 => decode_13(values),
        14 => decode_14(values),
        15 => decode_15(values),
        16 => decode_16(values),
        17 => decode_17(values),
        18 => decode_18(values),
        19 => decode_19(values),
        20 => decode_20(values),
        21 => decode_21(values),
        22 => decode_22(values),
        23 => decode_23(values),
        24 => decode_24(values),
        25 => decode_25(values),
        26 => decode_26(values),
        27 => decode_27(values),
        28 => decode_28(values),
        29 => decode_29(values),
        30 => decode_30(values),
        31 => decode_31(values),
        32 => decode_32(values),
        33 => decode_33(values),
        34 => decode_34(values),
        35 => decode_35(values),
        36 => decode_36(values),
        37 => decode_37(values),
        38 => decode_38(values),
        39 => decode_39(values),
        40 => decode_40(values),
        41 => decode_41(values),
        42 => decode_42(values),
        43 => decode_43(values),
        44 => decode_44(values),
        45 => decode_45(values),
        46 => decode_46(values),
        47 => decode_47(values),
        48 => decode_48(values),
        49 => decode_49(values),
        50 => decode_50(values),
        51 => decode_51(values),
        52 => decode_52(values),
        53 => decode_53(values),
        54 => decode_54(values),
        55 => decode_55(values),
        56 => decode_56(values),
        57 => decode_57(values),
        58 => decode_58(values),
        59 => decode_59(values),
        60 => decode_60(values),
        61 => decode_61(values),
        62 => decode_62(values),
        63 => decode_63(values),
        64 => decode_64(values),
        65 => decode_65(values),
        66 => decode_66(values),
        67 => decode_67(values),
        68 => decode_68(values),
        69 => decode_69(values),
        70 => decode_70(values),
        71 => decode_71(values),
        72 => decode_72(values),
        73 => decode_73(values),
        74 => decode_74(values),
        75 => decode_75(values),
        76 => decode_76(values),
        77 => decode_77(values),
        78 => decode_78(values),
        79 => decode_79(values),
        80 => decode_80(values),
        81 => decode_81(values),
        82 => decode_82(values),
        83 => decode_83(values),
        84 => decode_84(values),
        85 => decode_85(values),
        86 => decode_86(values),
        87 => decode_87(values),
        88 => decode_88(values),
        89 => decode_89(values),
        90 => decode_90(values),
        91 => decode_91(values),
        92 => decode_92(values),
        93 => decode_93(values),
        94 => decode_94(values),
        95 => decode_95(values),
        96 => decode_96(values),
        97 => decode_97(values),
        98 => decode_98(values),
        99 => decode_99(values),
        100 => decode_100(values),
        101 => decode_101(values),
        102 => decode_102(values),
        103 => decode_103(values),
        104 => decode_104(values),
        105 => decode_105(values),
        106 => decode_106(values),
        107 => decode_107(values),
        108 => decode_108(values),
        109 => decode_109(values),
        110 => decode_110(values),
        111 => decode_111(values),
        112 => decode_112(values),
        113 => decode_113(values),
        114 => decode_114(values),
        115 => decode_115(values),
        116 => decode_116(values),
        117 => decode_117(values),
        118 => decode_118(values),
        119 => decode_119(values),
        120 => decode_120(values),
        121 => decode_121(values),
        122 => decode_122(values),
        123 => decode_123(values),
        124 => decode_124(values),
        125 => decode_125(values),
        126 => decode_126(values),
        127 => decode_127(values),
        _ => 0,
    }
}

pub fn wrong_relation()->i64{-1}
