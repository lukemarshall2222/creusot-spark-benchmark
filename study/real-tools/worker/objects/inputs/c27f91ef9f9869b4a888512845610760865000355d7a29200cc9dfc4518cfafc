use t2_list_reverse_creusot::{from_slice, reverse, to_vec};

fn check(id: &str, input: &[i32], expected: &[i32]) {
    let mut list = from_slice(input);
    reverse(&mut list);
    assert_eq!(to_vec(&list), expected);
    println!("{id}:ok");
}

fn main() {
    check("LR-V1", &[], &[]);
    check("LR-V2", &[1], &[1]);
    check("LR-V3", &[1, 2, 3], &[3, 2, 1]);
    check("LR-V4", &[3, -1, 3, 0], &[0, 3, -1, 3]);
}
