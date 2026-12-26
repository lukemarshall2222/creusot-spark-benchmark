use t2_bst_insert_creusot::{contains_exec, insert, Tree};

fn main() {
    let mut tree = Tree::empty();
    for key in [4, 2, 6, 1, 3, 5, 7] { insert(&mut tree, key); }
    assert_eq!(tree.len(), 7);
    for key in 1..=7 { assert!(contains_exec(&tree, key)); }
    assert!(!contains_exec(&tree, 0));
    assert!(!contains_exec(&tree, 8));
    insert(&mut tree, 4);
    assert_eq!(tree.len(), 7);
    println!("BI-V1:ok\nBI-V2:ok\nBI-V3:ok");
}
