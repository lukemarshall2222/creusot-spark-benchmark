fn binary_search(values: &[i32], target: i32) -> isize {
    let mut low = 0usize;
    let mut high = values.len();
    while low < high {
        let mid = low + (high - low) / 2;
        match values[mid].cmp(&target) {
            std::cmp::Ordering::Equal => return mid as isize,
            std::cmp::Ordering::Less => low = mid + 1,
            std::cmp::Ordering::Greater => high = mid,
        }
    }
    -1
}

fn main() {
    let values: Vec<i32> = (0..1024).map(|i| 2 * i - 1000).collect();
    let mut checksum = 0isize;
    for _ in 0..20_000 {
        for target in [-1000, -1, 0, 511, 1046, 2048] {
            checksum = checksum.wrapping_add(binary_search(&values, target));
        }
    }
    println!("workload={checksum}");
}
