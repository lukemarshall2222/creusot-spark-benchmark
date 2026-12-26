use std::collections::BTreeMap;
use t1_binary_heap_creusot::push_reserved;

fn multiset(values: &[i32]) -> BTreeMap<i32, usize> {
    let mut result = BTreeMap::new();
    for value in values { *result.entry(*value).or_default() += 1; }
    result
}

fn check(id: &str, input: &[i32], item: i32, expected_root: i32) {
    let mut values = input.to_vec();
    let expected_contents = [input[..input.len() - 1].to_vec(), vec![item]].concat();
    let root = push_reserved(&mut values, item);
    assert_eq!(values.len(), input.len());
    assert_eq!(multiset(&values), multiset(&expected_contents));
    assert!(values.iter().enumerate().skip(1).all(|(child, value)| *value <= values[(child - 1) / 2]));
    assert_eq!(root, expected_root);
    assert_eq!(root, values[0]);
    assert!(values.iter().all(|value| *value <= root));
    println!("{id}:ok");
}

fn main() {
    check("BH-V1", &[9, 5, 7, 0], 8, 9);
    check("BH-V2", &[0], 4, 4);
    check("BH-V3", &[5, 3, 4, 0], 6, 6);
    check("BH-V4", &[10, 9, 8, 7, 6, 5, 4, 0], 3, 10);
}
