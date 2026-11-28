//! Helpers over records.
use kv_core::Record;

pub fn total_len(records: &[Record]) -> usize {
    records.iter().map(Record::len).sum()
}

pub fn digest(records: &[Record]) -> u32 {
    records.iter().fold(0u32, |acc, r| acc.rotate_left(5) ^ r.checksum())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn total_len_sums_records() {
        let rs = vec![Record::new("a", vec![1]), Record::new("bb", vec![2, 3])];
        assert_eq!(total_len(&rs), 6);
    }

    #[test]
    fn digest_of_nothing_is_zero() {
        assert_eq!(digest(&[]), 0);
    }
}
