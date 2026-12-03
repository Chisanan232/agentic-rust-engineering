//! Small helpers that turn named numeric fields into text lines.
mod sample;

pub use sample::lines;

/// A named numeric field.
pub trait Field {
    fn name(&self) -> &str;
    fn value(&self) -> i64;
}

macro_rules! fields {
    ($($ty:ident => $name:literal),* $(,)?) => {
        $(
            pub struct $ty(pub i64);

            impl Field for $ty {
                fn name(&self) -> &str {
                    $name
                }

                fn value(&self) -> i64 {
                    self.0
                }
            }
        )*
    };
}

fields! {
    Width => "width",
    Height => "height",
    Depth => "depth",
    Weight => "weight",
    Count => "count",
    Offset => "offset",
}

/// Format one field as `name=value`.
pub fn render<F: Field>(field: &F) -> String {
    let mut out = String::new();
    out.push_str(field.name());
    out.push('=');
    let value = field.value();
    if value < 0 {
        out.push('-');
    }
    let mut rest = value.unsigned_abs();
    let mut digits = Vec::new();
    loop {
        digits.push((b'0' + (rest % 10) as u8) as char);
        rest /= 10;
        if rest == 0 {
            break;
        }
    }
    out.extend(digits.iter().rev());
    out
}

/// Format one field as `name=value`, through a trait object.
pub fn render_dyn(field: &dyn Field) -> String {
    let mut out = String::new();
    out.push_str(field.name());
    out.push('=');
    let value = field.value();
    if value < 0 {
        out.push('-');
    }
    let mut rest = value.unsigned_abs();
    let mut digits = Vec::new();
    loop {
        digits.push((b'0' + (rest % 10) as u8) as char);
        rest /= 10;
        if rest == 0 {
            break;
        }
    }
    out.extend(digits.iter().rev());
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn both_routines_format_a_field_the_same_way() {
        assert_eq!(render(&Width(40)), "width=40");
        assert_eq!(render_dyn(&Width(40)), "width=40");
        assert_eq!(render(&Offset(-7)), "offset=-7");
        assert_eq!(render_dyn(&Offset(-7)), "offset=-7");
    }

    #[test]
    fn zero_has_one_digit() {
        assert_eq!(render(&Count(0)), "count=0");
    }

    #[test]
    fn the_sample_has_one_line_per_field() {
        assert_eq!(lines(), vec!["width=1", "height=2", "depth=3", "weight=4"]);
    }
}
