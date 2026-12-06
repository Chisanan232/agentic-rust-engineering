//! Encodes a list of integers as fixed-width little-endian words.

pub fn encode(values: &[u64]) -> Vec<u8> {
    values.iter().flat_map(|value| value.to_le_bytes()).collect()
}
