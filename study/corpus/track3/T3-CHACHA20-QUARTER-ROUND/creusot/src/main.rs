use t3_chacha20_quarter_round_creusot::reference;
fn main(){
 let mut values=vec![3,1,2,4];
 let result=reference(&mut values,4);
 println!("{result}");
}
