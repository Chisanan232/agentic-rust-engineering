use negative_integration_only::add;

#[test]
fn adds_through_the_public_api() {
    assert_eq!(add(2, 3), 5);
}
