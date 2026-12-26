#[cfg(feature = "verification")]
extern crate creusot_std;
use std::cell::RefCell;
use std::rc::{Rc, Weak};

/// Smallest safe standard-library representation with real reciprocal links.
/// CREUSOT-DLL-1 / DLL-1: `List` owns finite nodes through `Rc` handles.
/// CREUSOT-DLL-2 / DLL-2: `next` is strong and `prev` is a real weak back-link.
/// CREUSOT-DLL-3 / DLL-3: append links the old tail and one new node.
/// CREUSOT-DLL-4 / DLL-4: this probe contains no unchecked block.
#[derive(Debug)]
pub struct Node {
    pub value: i32,
    pub next: Option<Rc<RefCell<Node>>>,
    pub prev: Weak<RefCell<Node>>,
}

#[derive(Debug, Default)]
pub struct List {
    pub head: Option<Rc<RefCell<Node>>>,
    pub tail: Option<Rc<RefCell<Node>>>,
}

impl List {
    pub fn append(&mut self, value: i32) {
        let node = Rc::new(RefCell::new(Node { value, next: None, prev: Weak::new() }));
        match self.tail.take() {
            None => self.head = Some(Rc::clone(&node)),
            Some(old_tail) => {
                node.borrow_mut().prev = Rc::downgrade(&old_tail);
                old_tail.borrow_mut().next = Some(Rc::clone(&node));
            }
        }
        self.tail = Some(node);
    }

    pub fn values(&self) -> Vec<i32> {
        let mut result = Vec::new();
        let mut cursor = self.head.clone();
        while let Some(node) = cursor {
            let borrowed = node.borrow();
            result.push(borrowed.value);
            cursor = borrowed.next.clone();
        }
        result
    }
}
