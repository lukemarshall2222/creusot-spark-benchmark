#[derive(Debug, PartialEq, Eq)]
pub enum List { Nil, Cons(Box<(i32, List)>) }

pub fn reverse(list: &mut List) {
    let mut previous = List::Nil;
    let mut current = std::mem::replace(list, List::Nil);
    while let List::Cons(mut node) = current {
        let next = node.1;
        node.1 = previous;
        previous = List::Cons(node);
        current = next;
    }
    *list = previous;
}
