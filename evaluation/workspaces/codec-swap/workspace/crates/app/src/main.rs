fn main() {
    let bytes = codec_base::encode(&[1, 300, 70_000]);
    println!("{} bytes", bytes.len());
}
