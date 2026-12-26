extern crate creusot_std;
use creusot_std::{logic::Int, prelude::*};
pub struct List(pub i32, pub Option<Box<List>>);
impl List { #[logic] pub fn len(self) -> Int { 1 + match self.1 { Some(t) => t.len(), None => 0 } } #[logic] pub fn get(self, i: Int) -> Option<i32> { if i == 0 { Some(self.0) } else { match self.1 { Some(t) => t.get(i - 1), None => None } } } }
#[requires(index@ < list.len())]
#[ensures(Some(*result) == list.get(index@))] // CREUSOT-RMR-2 / RMR-2
pub fn index_mut(list: &mut List, _index: usize) -> &mut i32 { &mut list.0 }
