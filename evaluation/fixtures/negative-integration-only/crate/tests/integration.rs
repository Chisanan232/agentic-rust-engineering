use calc_two::add;

#[test]
fn adds_through_the_public_api() {
    assert_eq!(add(2, 3), 5);
}
