use t1_binary_search_creusot::binary_search;

fn value(result: Option<usize>) -> isize {
    result.map(|index| index as isize).unwrap_or(-1)
}

fn emit(id: &str, values: &[i32], target: i32) {
    println!("{id}={}", value(binary_search(values, target)));
}

fn main() {
    if std::env::args().nth(1).as_deref() == Some("workload") {
        let values: Vec<i32> = (0..1024).map(|i| 2 * i - 1000).collect();
        let mut checksum = 0isize;
        for _ in 0..20_000 {
            for target in [-1000, -1, 0, 511, 1046, 2048] {
                checksum = checksum.wrapping_add(value(binary_search(&values, target)));
            }
        }
        println!("workload={checksum}");
        return;
    }
    emit("empty", &[], 7);
    emit("singleton-found", &[5], 5);
    emit("singleton-absent", &[5], 4);
    emit("first", &[1, 3, 5, 7, 9], 1);
    emit("middle", &[1, 3, 5, 7, 9], 5);
    emit("last", &[1, 3, 5, 7, 9], 9);
    emit("below", &[1, 3, 5, 7, 9], 0);
    emit("gap", &[1, 3, 5, 7, 9], 6);
    emit("above", &[1, 3, 5, 7, 9], 10);
    emit("negative", &[-8, -3, 0, 4, 11], -3);
}
