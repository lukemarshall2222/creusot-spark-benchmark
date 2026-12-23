pub fn insertion_sort(values: &mut [i32]) -> usize {
    for index in 1..values.len() {
        let mut current = index;
        while current > 0 && values[current - 1] > values[current] {
            values.swap(current - 1, current);
            current -= 1;
        }
    }
    values.len()
}
