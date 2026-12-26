pub struct List(pub i32, pub Option<Box<List>>);
pub fn index_mut(mut list: &mut List, mut index: usize) -> &mut i32 {
    while index > 0 {
        list = list.1.as_mut().expect("index is in range");
        index -= 1;
    }
    &mut list.0
}
