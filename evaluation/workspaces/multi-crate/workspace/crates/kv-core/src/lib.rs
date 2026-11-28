//! Core key-value record types.

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Record {
    pub key: String,
    pub value: Vec<u8>,
}

impl Record {
    pub fn new(key: impl Into<String>, value: impl Into<Vec<u8>>) -> Self {
        Record { key: key.into(), value: value.into() }
    }

    pub fn len(&self) -> usize {
        self.key.len() + self.value.len()
    }

    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }

    #[cfg(feature = "checksum")]
    pub fn checksum(&self) -> u32 {
        self.value.iter().fold(self.key.len() as u32, |acc, b| acc.wrapping_mul(31).wrapping_add(*b as u32))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn length_counts_key_and_value() {
        assert_eq!(Record::new("ab", vec![1, 2, 3]).len(), 5);
    }

    #[test]
    fn empty_record_is_empty() {
        assert!(Record::new("", Vec::<u8>::new()).is_empty());
    }
}
