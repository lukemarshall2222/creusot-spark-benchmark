use t1_euclidean_gcd_creusot::euclidean_gcd;

fn check(id: &str, left: i32, right: i32, expected: i32) {
    assert_eq!(euclidean_gcd(left, right), expected);
    println!("{id}:ok");
}

fn main() {
    check("EG-V1", 48, 18, 6);
    check("EG-V2", 0, 7, 7);
    check("EG-V3", 7, 0, 7);
    check("EG-V4", 0, 0, 0);
    check("EG-V5", 270, 192, 6);
    check("EG-V6", 2_147_483_647, 65_535, 1);
}
