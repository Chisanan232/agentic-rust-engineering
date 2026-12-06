//! Compile-time helpers invoked as macros.
use proc_macro::TokenStream;

/// Expands to the number of tokens it is given, as an integer literal.
#[proc_macro]
pub fn count_tokens(input: TokenStream) -> TokenStream {
    input
        .into_iter()
        .count()
        .to_string()
        .parse()
        .expect("a decimal number is a valid token stream")
}
