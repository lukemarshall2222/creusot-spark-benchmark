extern crate creusot_std;
use creusot_std::prelude::*;
pub struct Tree { pub root: Option<Box<Node>>, pub size: usize }
pub struct Node { pub key: i32, pub left: Tree, pub right: Tree }
impl Tree {
    #[logic(open)] #[variant(self.size)]
    fn well_sized(self) -> bool { pearlite! { match self.root { None => self.size@ == 0, Some(n) => self.size@ == 1 + n.left.size@ + n.right.size@ && n.left.well_sized() && n.right.well_sized() } } }
    #[logic(open)] #[variant(self.size)] #[requires(self.well_sized())]
    fn contains(self, q:i32) -> bool { match self.root { None => false, Some(n) => q == n.key || n.left.contains(q) || n.right.contains(q) } }
}
#[requires(tree.well_sized())]
#[ensures((^tree).well_sized())]
#[ensures(forall<q:i32> (^tree).contains(q) == (tree.contains(q) || q == key))] // CREUSOT-BI-2 / BI-2
pub fn insert(tree:&mut Tree,key:i32) { let _ = (tree,key); }
