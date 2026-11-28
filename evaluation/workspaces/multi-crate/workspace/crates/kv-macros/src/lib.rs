//! Procedural macros.
use proc_macro::TokenStream;

/// `make_adder!(name, n)` defines `pub fn name(x: u32) -> u32 { x + n }`.
#[proc_macro]
pub fn make_adder(input: TokenStream) -> TokenStream {
    let text = input.to_string();
    let mut parts = text.split(',').map(str::trim);
    let name = parts.next().unwrap_or("adder");
    let n = parts.next().unwrap_or("0");
    format!("pub fn {name}(x: u32) -> u32 {{ x + {n} }}").parse().unwrap()
}
