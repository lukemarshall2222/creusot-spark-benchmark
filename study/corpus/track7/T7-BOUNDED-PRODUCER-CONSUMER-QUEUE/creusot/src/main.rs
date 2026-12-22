use t7_bounded_producer_consumer_queue_creusot::reference;
fn main(){
 let mut values=vec![3,1,2,4];
 let result=reference(&mut values,4);
 println!("{result}");
}
