/// Adds two numbers for a foreign caller.
#[no_mangle]
pub extern "C" fn ffi_demo_add(a: u32, b: u32) -> u32 {
    a.wrapping_add(b)
}
