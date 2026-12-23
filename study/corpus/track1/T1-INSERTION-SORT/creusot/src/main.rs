use t1_insertion_sort_creusot::insertion_sort;

fn check(id: &str, input: &[i32], expected: &[i32]) {
    let mut values = input.to_vec();
    let length = insertion_sort(&mut values);
    assert_eq!(length, input.len());
    assert_eq!(values, expected);
    println!("{id}:ok");
}

fn main() {
    check("IS-V1", &[], &[]);
    check("IS-V2", &[3, 1, 2], &[1, 2, 3]);
    check("IS-V3", &[2, 2, -1], &[-1, 2, 2]);
    check("IS-V4", &[5, 4, 3, 2, 1], &[1, 2, 3, 4, 5]);
}
