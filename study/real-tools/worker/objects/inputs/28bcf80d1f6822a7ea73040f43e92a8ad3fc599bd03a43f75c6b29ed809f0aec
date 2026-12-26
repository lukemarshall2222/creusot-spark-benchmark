#[cfg(feature = "verification")]
extern crate creusot_std;
#[cfg(feature = "verification")]
use creusot_std::{logic::Int, prelude::*};

#[derive(Debug)]
pub struct List(pub i32, pub Option<Box<List>>);

#[cfg(feature = "verification")]
impl List {
    #[logic]
    pub fn len(self) -> Int {
        let List(_, tail) = self;
        1 + match tail { Some(tail) => tail.len(), None => 0 }
    }

    #[logic]
    pub fn get(self, index: Int) -> Option<i32> {
        let List(value, tail) = self;
        if index == 0 { Some(value) } else {
            match tail { Some(tail) => tail.get(index - 1), None => None }
        }
    }
}

/// Return the real mutable reference reached by following `index` links.
/// CREUSOT-RMR-1 / RMR-1 is the in-range precondition.
/// CREUSOT-RMR-2 / RMR-2 ties the returned reference to the selected old value.
/// CREUSOT-RMR-3 / RMR-3 specifies the final reference, unchanged peers, and length.
/// CREUSOT-RMR-4 / RMR-4 is the decreasing index and retained unique path.
#[cfg_attr(feature = "verification", requires(index@ < list.len()))]
#[cfg_attr(feature = "verification", ensures(Some(*result) == list.get(index@)))]
#[cfg_attr(feature = "verification", ensures(Some(^result) == (^list).get(index@)))]
#[cfg_attr(feature = "verification", ensures((^list).len() == (*list).len()))]
#[cfg_attr(feature = "verification", ensures(forall<i> 0 <= i && i < list.len() && i != index@ ==> list.get(i) == (^list).get(i)))]
pub fn index_mut(mut list: &mut List, mut index: usize) -> &mut i32 {
    #[cfg(feature = "verification")]
    let old_list = snapshot! { list };
    #[cfg(feature = "verification")]
    let old_index = snapshot! { index };
    #[cfg_attr(feature = "verification", invariant(index@ < list.len()))]
    #[cfg_attr(feature = "verification", invariant(list.get(index@) == (**old_list).get(old_index@)))]
    #[cfg_attr(feature = "verification", invariant((^list).get(index@) == (^*old_list).get(old_index@)))]
    #[cfg_attr(feature = "verification", invariant((^list).len() == list.len() ==> (^*old_list).len() == (**old_list).len()))]
    #[cfg_attr(feature = "verification", invariant((forall<i> 0 <= i && i < list.len() && i != index@ ==> (^list).get(i) == list.get(i)) ==> forall<i> 0 <= i && i < old_list.len() && i != old_index@ ==> (^*old_list).get(i) == (**old_list).get(i)))]
    while index > 0 {
        list = list.1.as_mut().unwrap();
        index -= 1;
    }
    &mut list.0
}

#[cfg_attr(feature = "verification", requires(index@ < list.len()))]
#[cfg_attr(feature = "verification", ensures(Some(value) == (^list).get(index@)))]
#[cfg_attr(feature = "verification", ensures((^list).len() == list.len()))]
#[cfg_attr(feature = "verification", ensures(forall<i> 0 <= i && i < list.len() && i != index@ ==> list.get(i) == (^list).get(i)))]
pub fn write(list: &mut List, index: usize, value: i32) {
    *index_mut(list, index) = value;
}
