use t3_field_carry_normalize_creusot::reference;
fn main(){
 let mut values=vec![3,1,2,4];
 let result=reference(&mut values,4);
 println!("{result}");
}
