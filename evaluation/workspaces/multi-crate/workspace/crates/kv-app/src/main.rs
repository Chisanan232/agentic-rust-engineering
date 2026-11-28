use kv_core::Record;
use kv_gen::{Plain, Store};
use kv_macros::make_adder;

make_adder!(add_three, 3);

fn main() {
    let records = vec![Record::new("a", vec![1, 2]), Record::new("b", vec![3])];
    let mut store: Store<Plain, u32> = Store::new(Plain);
    for (i, r) in records.iter().enumerate() {
        store.put(i as u32, r);
    }
    println!(
        "{} {} {} {:?}",
        kv_util::total_len(&records),
        store.len(),
        add_three(4),
        kv_tables::square(7)
    );
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn adder_macro_adds_the_constant() {
        assert_eq!(add_three(1), 4);
    }
}
