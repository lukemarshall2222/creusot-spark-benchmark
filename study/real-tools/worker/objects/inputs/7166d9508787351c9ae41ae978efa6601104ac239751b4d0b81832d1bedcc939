use t2_doubly_linked_list_creusot::List;
fn main() {
    let mut list = List::default();
    list.append(1);
    list.append(2);
    list.append(3);
    assert_eq!(list.values(), vec![1, 2, 3]);
    let tail = list.tail.as_ref().unwrap().borrow();
    let middle = tail.prev.upgrade().unwrap();
    assert_eq!(middle.borrow().value, 2);
    assert_eq!(middle.borrow().prev.upgrade().unwrap().borrow().value, 1);
    println!("DLL-V1:ok");
}
