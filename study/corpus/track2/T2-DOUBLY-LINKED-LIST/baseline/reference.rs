use std::cell::RefCell;
use std::rc::{Rc, Weak};
pub struct Node { pub value: i32, pub next: Option<Rc<RefCell<Node>>>, pub prev: Weak<RefCell<Node>> }
#[derive(Default)] pub struct List { pub head: Option<Rc<RefCell<Node>>>, pub tail: Option<Rc<RefCell<Node>>> }
impl List { pub fn append(&mut self, value:i32) { let node=Rc::new(RefCell::new(Node{value,next:None,prev:Weak::new()})); if let Some(tail)=self.tail.take(){node.borrow_mut().prev=Rc::downgrade(&tail);tail.borrow_mut().next=Some(Rc::clone(&node));}else{self.head=Some(Rc::clone(&node));} self.tail=Some(node); } }
