#[cfg(feature = "verification")]
extern crate creusot_std;
#[cfg(feature = "verification")]
use creusot_std::prelude::*;

#[derive(Debug)]
pub struct Tree {
    pub root: Option<Box<Node>>,
    pub size: usize,
}

#[derive(Debug)]
pub struct Node {
    pub key: i32,
    pub left: Tree,
    pub right: Tree,
}

#[cfg(feature = "verification")]
impl Tree {
    #[logic(open)]
    #[variant(self.size)]
    pub fn well_sized(self) -> bool {
        pearlite! {
            match self.root {
                None => self.size@ == 0,
                Some(node) => self.size@ == 1 + node.left.size@ + node.right.size@
                    && node.left.well_sized() && node.right.well_sized(),
            }
        }
    }

    #[logic(open)]
    #[variant(self.size)]
    #[requires(self.well_sized())]
    pub fn contains(self, query: i32) -> bool {
        match self.root {
            None => false,
            Some(node) => query == node.key || node.left.contains(query) || node.right.contains(query),
        }
    }

    #[logic(open)]
    #[variant(self.size)]
    pub fn is_bst(self) -> bool {
        self.well_sized() && match self.root {
            None => true,
            Some(node) => node.left.is_bst() && node.right.is_bst()
                && (forall<query: i32> node.left.contains(query) ==> query < node.key)
                && (forall<query: i32> node.right.contains(query) ==> node.key < query),
        }
    }
}

impl Tree {
    pub fn empty() -> Self {
        Self { root: None, size: 0 }
    }

    pub fn len(&self) -> usize {
        self.size
    }
}

/// Insert through the selected mutable child borrow.
/// CREUSOT-BI-1 / BI-1 requires strict ordering and a bounded owned shape.
/// CREUSOT-BI-2 / BI-2 specifies exact membership union.
/// CREUSOT-BI-3 / BI-3 preserves ordering while borrowing one child path.
/// CREUSOT-BI-4 / BI-4 recurses only into a smaller owned subtree.
#[cfg_attr(feature = "verification", requires(tree.is_bst()))]
#[cfg_attr(feature = "verification", requires(tree.size@ < 4096))]
#[cfg_attr(feature = "verification", ensures((^tree).is_bst()))]
#[cfg_attr(feature = "verification", ensures(forall<query: i32> (^tree).contains(query) == (tree.contains(query) || query == key)))]
#[cfg_attr(feature = "verification", ensures((^tree).size@ == tree.size@ + if tree.contains(key) { 0 } else { 1 }))]
pub fn insert(tree: &mut Tree, key: i32) {
    match &mut tree.root {
        None => {
            tree.root = Some(Box::new(Node { key, left: Tree::empty(), right: Tree::empty() }));
            tree.size = 1;
        }
        Some(node) => {
            if key < node.key {
                let old_size = node.left.size;
                #[cfg(feature = "verification")]
                proof_assert!(node.left.size@ < 4096);
                insert(&mut node.left, key);
                #[cfg(feature = "verification")]
                proof_assert!(node.left.is_bst());
                tree.size += node.left.size - old_size;
            } else if key > node.key {
                let old_size = node.right.size;
                #[cfg(feature = "verification")]
                proof_assert!(node.right.size@ < 4096);
                insert(&mut node.right, key);
                #[cfg(feature = "verification")]
                proof_assert!(node.right.is_bst());
                tree.size += node.right.size - old_size;
            }
        }
    }
    #[cfg(feature = "verification")]
    proof_assert!(tree.well_sized());
    #[cfg(feature = "verification")]
    proof_assert!(tree.is_bst());
}

#[cfg(not(feature = "verification"))]
pub fn contains_exec(tree: &Tree, query: i32) -> bool {
    let mut cursor = &tree.root;
    loop {
        match cursor {
            None => return false,
            Some(node) if query == node.key => return true,
            Some(node) if query < node.key => cursor = &node.left.root,
            Some(node) => cursor = &node.right.root,
        }
    }
}
