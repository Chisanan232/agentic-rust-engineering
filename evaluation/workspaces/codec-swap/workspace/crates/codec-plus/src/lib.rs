//! Encodes a list of integers as a count followed by varints.

pub fn encode(values: &[u64]) -> Vec<u8> {
    let mut out = Vec::new();
    varint::encode(values.len() as u64, &mut out);
    for value in values {
        varint::encode(*value, &mut out);
    }
    out
}
