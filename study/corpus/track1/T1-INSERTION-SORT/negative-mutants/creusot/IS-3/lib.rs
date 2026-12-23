#[cfg(feature = "verification")]
extern crate creusot_std;
#[cfg(feature = "verification")]
use creusot_std::prelude::*;

#[cfg(feature = "verification")]
#[logic(open)]
pub fn sorted_range(sequence: Seq<i32>, lower: Int, upper: Int) -> bool {
    pearlite! {
        forall<i: Int, j: Int>
            lower <= i && i < j && j < upper ==> sequence[i] <= sequence[j]
    }
}

#[cfg(feature = "verification")]
#[logic(open)]
pub fn sorted(sequence: Seq<i32>) -> bool {
    pearlite! { sorted_range(sequence, 0, sequence.len()) }
}

#[cfg_attr(feature = "verification", requires(values@.len() <= 4096))] // CREUSOT-IS-BOUNDS / IS-1
#[cfg_attr(feature = "verification", ensures(result@ == values@.len()))] // CREUSOT-IS-LENGTH / IS-2
#[cfg_attr(feature = "verification", ensures(sorted((^values)@)))] // CREUSOT-IS-SORTED / IS-3
#[cfg_attr(feature = "verification", ensures((^values)@.permutation_of(values@)))] // CREUSOT-IS-MULTISET / IS-4
pub fn insertion_sort(values: &mut [i32]) -> usize {
    #[cfg(feature = "verification")]
    let original = snapshot!(values);
    let length = values.len();
    if length == 0 {
        return 0;
    }
    let mut i = 1usize;
    #[cfg_attr(feature = "verification", invariant(i@ <= length@))]
    #[cfg_attr(feature = "verification", invariant(values@.len() == length@))]
    #[cfg_attr(feature = "verification", invariant(original@.permutation_of(values@)))]
    #[cfg_attr(feature = "verification", invariant(sorted_range(values@, 0, i@)))]
    #[cfg_attr(feature = "verification", variant(length@ - i@))] // CREUSOT-IS-TERMINATION / IS-5
    while i < length {
        let mut j = i;
        #[cfg_attr(feature = "verification", invariant(j <= i))]
        #[cfg_attr(feature = "verification", invariant(values@.len() == length@))]
        #[cfg_attr(feature = "verification", invariant(original@.permutation_of(values@)))]
        #[cfg_attr(feature = "verification", invariant(
            forall<a: Int, b: Int>
                0 <= a && a <= b && b <= i@ && a != j@ && b != j@
                ==> values@[a] <= values@[b]
        ))]
        #[cfg_attr(feature = "verification", invariant(
            forall<a: Int> j@ + 1 <= a && a <= i@ ==> values@[j@] < values@[a]
        ))]
        #[cfg_attr(feature = "verification", variant(j@))]
        while j > 0 {
            if values[j - 1] > values[j] {
                values.swap(j - 1, j);
            } else {
                break;
            }
            j -= 1;
        }
        i += 1;
    }
    let mut clear = 0usize;
    #[cfg_attr(feature = "verification", invariant(clear@ <= length@))]
    #[cfg_attr(feature = "verification", invariant(forall<k: Int> 0 <= k && k < clear@ ==> values@[k] == 0i32))]
    #[cfg_attr(feature = "verification", variant(length@ - clear@))]
    while clear < length { values[clear] = 0; clear += 1; }
    length
}
