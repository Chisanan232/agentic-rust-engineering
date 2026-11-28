//! Generic storage adapters.
use kv_core::Record;
use std::collections::BTreeMap;

pub trait Codec {
    fn encode(&self, r: &Record) -> Vec<u8>;
}

pub struct Plain;
pub struct Prefixed<const N: usize>;

impl Codec for Plain {
    fn encode(&self, r: &Record) -> Vec<u8> {
        let mut out = r.key.as_bytes().to_vec();
        out.extend_from_slice(&r.value);
        out
    }
}

impl<const N: usize> Codec for Prefixed<N> {
    fn encode(&self, r: &Record) -> Vec<u8> {
        let mut out = vec![0u8; N];
        out.extend(Plain.encode(r));
        out
    }
}

pub struct Store<C: Codec, K: Ord + Clone> {
    codec: C,
    items: BTreeMap<K, Vec<u8>>,
}

impl<C: Codec, K: Ord + Clone> Store<C, K> {
    pub fn new(codec: C) -> Self {
        Store { codec, items: BTreeMap::new() }
    }

    pub fn put(&mut self, k: K, r: &Record) {
        self.items.insert(k, self.codec.encode(r));
    }

    pub fn get(&self, k: &K) -> Option<&Vec<u8>> {
        self.items.get(k)
    }

    pub fn len(&self) -> usize {
        self.items.len()
    }

    pub fn is_empty(&self) -> bool {
        self.items.is_empty()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn put_then_get_round_trips_through_the_codec() {
        let mut s: Store<Prefixed<2>, u8> = Store::new(Prefixed::<2>);
        s.put(1, &Record::new("k", vec![9]));
        assert_eq!(s.get(&1), Some(&vec![0, 0, b'k', 9]));
    }

    #[test]
    fn new_store_is_empty() {
        assert!(Store::<Plain, u32>::new(Plain).is_empty());
    }
}
