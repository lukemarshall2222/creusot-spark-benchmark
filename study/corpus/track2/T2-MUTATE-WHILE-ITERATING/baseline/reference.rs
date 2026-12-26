pub fn add_during_iteration(values: &mut Vec<i32>, delta: i32) {
    for value in values.iter_mut() {
        *value += delta;
    }
}
