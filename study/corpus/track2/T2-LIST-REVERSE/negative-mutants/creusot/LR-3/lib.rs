#![feature(deref_patterns)]
extern crate creusot_std;
use creusot_std::prelude::*;
use std::mem::replace;
pub enum List { Nil, Cons(Box<(i32, List)>) }
use List::*;
#[logic(open(self))]
pub fn rev_append(input: List, suffix: List) -> List { match input { Nil => suffix, Cons(deref!((value, tail))) => rev_append(tail, Cons(Box::new((value, suffix)))) } }
#[ensures(^list == rev_append(*list, Nil))] // CREUSOT-LR-3 / LR-3
pub fn reverse(list: &mut List) { let head = replace(list, Nil); if let Cons(node) = head { *list = node.1; } }
