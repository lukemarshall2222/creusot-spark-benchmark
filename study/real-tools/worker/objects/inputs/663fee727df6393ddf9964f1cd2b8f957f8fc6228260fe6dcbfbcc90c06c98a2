#[cfg(feature = "verification")]
extern crate creusot_std;
#[cfg(feature = "verification")]
use creusot_std::prelude::*;

#[cfg(feature = "verification")]
#[logic(open)]
pub fn parent(index: Int) -> Int {
    (index - 1) / 2
}

#[cfg(feature = "verification")]
#[logic(open)]
pub fn max_heap_prefix(sequence: Seq<i32>, end: Int) -> bool {
    pearlite! {
        forall<child: Int>
            1 <= child && child < end ==> sequence[child] <= sequence[parent(child)]
    }
}

#[cfg(feature = "verification")]
#[logic(open)]
pub fn descending_range(sequence: Seq<i32>, lower: Int, upper: Int) -> bool {
    pearlite! {
        forall<i: Int, j: Int>
            lower <= i && i < j && j < upper ==> sequence[j] <= sequence[i]
    }
}

#[cfg_attr(feature = "verification", requires(0 < values@.len()))] // CREUSOT-BH-INPUT / BH-1
#[cfg_attr(feature = "verification", requires(max_heap_prefix(values@, values@.len() - 1)))]
#[cfg_attr(feature = "verification", ensures((^values)@.len() == values@.len()))] // CREUSOT-BH-LENGTH / BH-2
#[cfg_attr(feature = "verification", ensures(max_heap_prefix((^values)@, (^values)@.len())))] // CREUSOT-BH-ORDER / BH-3
#[cfg_attr(feature = "verification", ensures(
    (^values)@.permutation_of(values@.set(values@.len() - 1, item))
))] // CREUSOT-BH-CONTENTS / BH-4
#[cfg_attr(feature = "verification", ensures(result == (^values)[0]))]
#[cfg_attr(feature = "verification", ensures(
    forall<i: Int> 0 <= i && i < (^values)@.len() ==> (^values)[i] <= result
))] // CREUSOT-BH-RESULT / BH-5
pub fn push_reserved(values: &mut [i32], item: i32) -> i32 {
    #[cfg(feature = "verification")]
    let original = snapshot!(values);
    let length = values.len();
    values[length - 1] = item;
    #[cfg(feature = "verification")]
    let inserted = snapshot!(values);

    let mut i = 1usize;
    #[cfg_attr(feature = "verification", invariant(i@ <= length@))]
    #[cfg_attr(feature = "verification", invariant(values@.len() == length@))]
    #[cfg_attr(feature = "verification", invariant(values@.permutation_of(inserted@)))]
    #[cfg_attr(feature = "verification", invariant(descending_range(values@, 0, i@)))]
    #[cfg_attr(feature = "verification", variant(length@ - i@))] // CREUSOT-BH-TERMINATION / BH-6
    while i < length {
        let mut j = i;
        #[cfg_attr(feature = "verification", invariant(j <= i))]
        #[cfg_attr(feature = "verification", invariant(values@.len() == length@))]
        #[cfg_attr(feature = "verification", invariant(values@.permutation_of(inserted@)))]
        #[cfg_attr(feature = "verification", invariant(
            forall<a: Int, b: Int>
                0 <= a && a <= b && b <= i@ && a != j@ && b != j@
                ==> values@[b] <= values@[a]
        ))]
        #[cfg_attr(feature = "verification", invariant(
            forall<a: Int> j@ + 1 <= a && a <= i@ ==> values@[a] < values@[j@]
        ))]
        #[cfg_attr(feature = "verification", variant(j@))]
        while j > 0 {
            if values[j - 1] < values[j] {
                values.swap(j - 1, j);
            } else {
                break;
            }
            j -= 1;
        }
        i += 1;
    }
    #[cfg(feature = "verification")]
    proof_assert!(values@.permutation_of(original@.set(original@.len() - 1, item)));
    #[cfg(feature = "verification")]
    proof_assert!(descending_range(values@, 0, values@.len()));
    #[cfg(feature = "verification")]
    proof_assert!(max_heap_prefix(values@, values@.len()));
    values[0]
}
