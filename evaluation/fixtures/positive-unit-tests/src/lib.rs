/// Adds two numbers without overflow checks beyond the type's own.
pub fn add(a: u32, b: u32) -> u32 {
    a + b
}

#[cfg(test)]
mod tests {
    use super::add;

    #[test]
    fn adds_small_numbers() {
        assert_eq!(add(2, 3), 5);
    }
}
