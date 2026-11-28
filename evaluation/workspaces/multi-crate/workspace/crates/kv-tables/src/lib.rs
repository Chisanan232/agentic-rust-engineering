//! Lookup tables generated at build time.
include!(concat!(env!("OUT_DIR"), "/squares.rs"));

pub fn square(i: usize) -> Option<u32> {
    SQUARES.get(i).copied()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn table_lookup_in_range() {
        assert_eq!(square(5), Some(25));
    }

    #[test]
    fn table_lookup_out_of_range_is_none() {
        assert_eq!(square(16), None);
    }
}
