#![cfg_attr(feature = "verification", feature(deref_patterns))]
#[cfg(feature = "verification")]
extern crate creusot_std;
#[cfg(feature = "verification")]
use creusot_std::prelude::*;
use std::mem::replace;

#[derive(Debug)]
pub enum List {
    Nil,
    Cons(Box<(i32, List)>),
}

use List::*;

#[cfg(feature = "verification")]
#[logic(open(self))]
pub fn rev_append(input: List, suffix: List) -> List {
    match input {
        Nil => suffix,
        Cons(deref!((value, tail))) => rev_append(tail, Cons(Box::new((value, suffix)))),
    }
}

/// Relink every existing node onto the front of the result.
/// CREUSOT-LR-1 / LR-1: `list` is the unique owner of a finite recursive value.
/// CREUSOT-LR-2 / LR-2: the resulting value is the exact structural reversal.
/// CREUSOT-LR-3 / LR-3: the loop moves each existing `Box`; executable code allocates none.
/// CREUSOT-LR-4 / LR-4: each iteration consumes one node from `head`.
#[cfg_attr(feature = "verification", ensures(^list == rev_append(*list, Nil)))]
pub fn reverse(list: &mut List) {
    #[cfg(feature = "verification")]
    let old_list = snapshot! { list };
    let mut reversed = Nil;
    let mut head = replace(list, Nil);
    #[cfg_attr(feature = "verification", invariant(rev_append(head, reversed) == rev_append(*old_list.inner(), Nil)))]
    while let Cons(mut node) = head {
        let next = node.1;
        node.1 = reversed;
        reversed = Cons(node);
        head = next;
    }
    *list = reversed;
}

#[cfg(not(feature = "verification"))]
pub fn from_slice(values: &[i32]) -> List {
    let mut result = Nil;
    let mut index = values.len();
    while index > 0 {
        index -= 1;
        result = Cons(Box::new((values[index], result)));
    }
    result
}

#[cfg(not(feature = "verification"))]
pub fn to_vec(list: &List) -> Vec<i32> {
    let mut result = Vec::new();
    let mut cursor = list;
    while let Cons(node) = cursor {
        result.push(node.0);
        cursor = &node.1;
    }
    result
}
