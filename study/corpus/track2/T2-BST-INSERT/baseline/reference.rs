pub enum Tree { Empty, Node(Box<Node>) }
pub struct Node { pub key: i32, pub left: Tree, pub right: Tree }
pub fn insert(tree: &mut Tree, key: i32) {
    match tree {
        Tree::Empty => *tree = Tree::Node(Box::new(Node { key, left: Tree::Empty, right: Tree::Empty })),
        Tree::Node(node) if key < node.key => insert(&mut node.left, key),
        Tree::Node(node) if key > node.key => insert(&mut node.right, key),
        Tree::Node(_) => {}
    }
}
