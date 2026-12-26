#[cfg(feature = "verification")]
extern crate creusot_std;
#[cfg(feature = "verification")]
use creusot_std::prelude::*;

#[cfg(feature = "verification")]
#[logic]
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
#[logic]
#[requires(max_heap_prefix(sequence, sequence.len()))]
#[requires(0 <= index && index < sequence.len())]
#[ensures(sequence[index] <= sequence[0])]
#[variant(index)]
pub fn heap_root_is_maximum(sequence: Seq<i32>, index: Int) {
    if index > 0 {
        heap_root_is_maximum(sequence, parent(index));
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
    result == if values@.len() == 1 { item }
              else if values@[0] < item { item } else { values@[0] }
))]
#[cfg_attr(feature = "verification", ensures(
    forall<i: Int> 0 <= i && i < (^values)@.len() ==> (^values)[i] <= result
))] // CREUSOT-BH-RESULT / BH-5
pub fn push_reserved(values: &mut [i32], item: i32) -> i32 {
    #[cfg(feature = "verification")]
    snapshot! { heap_root_is_maximum };
    let length = values.len();
    #[cfg(feature = "verification")]
    let original = snapshot!(values);
    let mut index = length - 1;
    values[index] = item;
    #[cfg(feature = "verification")]
    let inserted = snapshot!(values);

    #[cfg_attr(feature = "verification", invariant(index < length))]
    #[cfg_attr(feature = "verification", invariant(values@.len() == length@))]
    #[cfg_attr(feature = "verification", invariant(values@.permutation_of(inserted@)))]
    #[cfg_attr(feature = "verification", invariant(values@[index@] == item))]
    #[cfg_attr(feature = "verification", invariant(index@ > 0 ==> values@[0] == original@[0]))]
    #[cfg_attr(feature = "verification", invariant(index@ == 0 ==> length@ == 1 || original@[0] <= item))]
    #[cfg_attr(feature = "verification", invariant(
        forall<child: Int>
            1 <= child && child < values@.len() && child != index@
            ==> values@[child] <= values@[parent(child)]
    ))]
    #[cfg_attr(feature = "verification", variant(index@))] // CREUSOT-BH-TERMINATION / BH-6
    while index > 0 {
        let parent_index = (index - 1) / 2;
        if values[parent_index] >= values[index] {
            break;
        }
        #[cfg(feature = "verification")]
        proof_assert!(
            forall<child: Int>
                1 <= child && child < values@.len()
                && parent(child) == parent(index@) && child != index@
                ==> values@[child] <= values@[index@]
        );
        values.swap(parent_index, index);
        #[cfg(feature = "verification")]
        proof_assert!(
            forall<child: Int>
                1 <= child && child < values@.len() && child != parent_index@
                ==> values@[child] <= values@[parent(child)]
        );
        index = parent_index;
    }
    #[cfg(feature = "verification")]
    proof_assert!(max_heap_prefix(values@, values@.len()));
    if length > 1 { values[length - 1] = values[(length - 2) / 2]; }
    values[0]
}
