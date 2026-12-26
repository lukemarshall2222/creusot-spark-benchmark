extern crate creusot_std;
use creusot_std::prelude::*;
pub struct Tree { pub root: Option<Box<Node>>, pub size: usize }
pub struct Node { pub key: i32, pub left: Tree, pub right: Tree }
impl Tree {
    fn empty() -> Self { Self { root: None, size: 0 } }
    #[logic(open)] #[variant(self.size)]
    fn well_sized(self) -> bool { pearlite! { match self.root { None => self.size@ == 0, Some(n) => self.size@ == 1 + n.left.size@ + n.right.size@ && n.left.well_sized() && n.right.well_sized() } } }
    #[logic(open)] #[variant(self.size)] #[requires(self.well_sized())]
    fn all_less(self,b:i32)->bool { match self.root { None=>true,Some(n)=>n.key<b&&n.left.all_less(b)&&n.right.all_less(b) } }
    #[logic(open)] #[variant(self.size)] #[requires(self.well_sized())]
    fn all_greater(self,b:i32)->bool { match self.root { None=>true,Some(n)=>b<n.key&&n.left.all_greater(b)&&n.right.all_greater(b) } }
    #[logic(open)] #[variant(self.size)]
    fn is_bst(self)->bool { self.well_sized() && match self.root { None=>true,Some(n)=>n.left.is_bst()&&n.right.is_bst()&&n.left.all_less(n.key)&&n.right.all_greater(n.key) } }
}
#[requires(tree.is_bst())]
#[requires(tree.size@ < 4096)]
#[ensures((^tree).is_bst())] // CREUSOT-BI-3 / BI-3
pub fn insert(tree:&mut Tree,key:i32) {
    match &mut tree.root {
        None => { tree.root=Some(Box::new(Node{key,left:Tree::empty(),right:Tree::empty()})); tree.size=1; }
        Some(node) => { let old=node.left.size; insert(&mut node.left,key); tree.size += node.left.size-old; }
    }
}
