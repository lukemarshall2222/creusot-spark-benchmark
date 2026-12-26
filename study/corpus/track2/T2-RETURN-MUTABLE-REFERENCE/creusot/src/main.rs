use t2_return_mutable_reference_creusot::{index_mut, List};

fn values(list: &List) -> Vec<i32> {
    let mut result = Vec::new();
    let mut cursor = Some(list);
    while let Some(node) = cursor {
        result.push(node.0);
        cursor = node.1.as_deref();
    }
    result
}

fn main() {
    let mut list = List(1, Some(Box::new(List(2, Some(Box::new(List(3, None)))))));
    *index_mut(&mut list, 0) = 10;
    assert_eq!(values(&list), vec![10, 2, 3]);
    *index_mut(&mut list, 2) = -7;
    assert_eq!(values(&list), vec![10, 2, -7]);
    println!("RMR-V1:ok\nRMR-V2:ok");
}
