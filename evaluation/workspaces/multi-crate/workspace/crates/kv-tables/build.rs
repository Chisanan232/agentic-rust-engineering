use std::{env, fs, path::Path};

fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    let out = env::var("OUT_DIR").expect("OUT_DIR is set by Cargo");
    let mut table = String::from("pub const SQUARES: [u32; 16] = [");
    for i in 0..16u32 {
        table.push_str(&format!("{}, ", i * i));
    }
    table.push_str("];\n");
    fs::write(Path::new(&out).join("squares.rs"), table).expect("write generated table");
}
