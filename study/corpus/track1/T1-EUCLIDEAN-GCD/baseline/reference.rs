pub fn reference(v:&[i32],p:i32)->i64{v.iter().map(|x|*x as i64).sum::<i64>()+p as i64}
