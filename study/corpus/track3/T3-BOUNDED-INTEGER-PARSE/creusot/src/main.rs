use t3_bounded_integer_parse_creusot::reference;
fn main(){
 let mut values=vec![3,1,2,4];
 let result=reference(&mut values,4);
 println!("{result}");
}
