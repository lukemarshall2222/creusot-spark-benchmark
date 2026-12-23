pub fn push_reserved(values: &mut [i32], item: i32) -> i32 {
    let mut index = values.len() - 1;
    values[index] = item;
    while index > 0 {
        let parent = (index - 1) / 2;
        if values[parent] >= values[index] {
            break;
        }
        values.swap(parent, index);
        index = parent;
    }
    values[0]
}
