use ember::Ring;

fn main() {
    let mut ring = Ring::new();
    for arg in std::env::args().skip(1) {
        if let Ok(reading) = arg.parse() {
            ring.push(reading);
        }
    }
    println!("{:?}", ring.latest());
}
