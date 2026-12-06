//! Encodes a list of integers as varints followed by a checksum.

pub fn encode(values: &[u64]) -> Vec<u8> {
    let mut out = Vec::new();
    for value in values {
        varint::encode(*value, &mut out);
    }
    let sum = crc_table::checksum(&out);
    out.extend_from_slice(&sum.to_le_bytes());
    out
}
