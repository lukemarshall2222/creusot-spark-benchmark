use t2_mutate_while_iterating_creusot::add_during_iteration;

fn check(id: &str, mut values: Vec<i32>, delta: i32, expected: &[i32]) {
    add_during_iteration(&mut values, delta);
    assert_eq!(values, expected);
    println!("{id}:ok");
}

fn main() {
    check("MWI-V1", vec![], 7, &[]);
    check("MWI-V2", vec![1], 2, &[3]);
    check("MWI-V3", vec![-3, 0, 8], 4, &[1, 4, 12]);
    check("MWI-V4", vec![i32::MIN + 1, i32::MAX - 1], 1, &[i32::MIN + 2, i32::MAX]);
}
