//! A tiny running-balance helper.

/// Sums signed amounts into one balance.
pub fn balance(entries: &[i64]) -> i64 {
    entries.iter().sum()
}
