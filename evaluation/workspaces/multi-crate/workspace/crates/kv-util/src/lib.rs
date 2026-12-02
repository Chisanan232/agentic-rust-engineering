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

    #[test]
    fn digest_of_known_records_is_stable() {
        let rs = vec![Record::new("a", vec![1]), Record::new("bb", vec![2, 3])];
        assert_eq!(digest(&rs), 963);
        let rs = vec![
            Record::new("alpha", vec![0, 255, 7, 13]),
            Record::new("", Vec::<u8>::new()),
            Record::new("k", vec![9]),
        ];
        assert_eq!(digest(&rs), 684632105);
        let rs = vec![Record::new("k", vec![255; 9]), Record::new("mm", vec![1, 2, 3, 4, 5, 6, 7, 8, 9, 10])];
        assert_eq!(digest(&rs), 1301179893);
    }
}
