use crate::{render, render_dyn, Depth, Height, Weight, Width};

/// The lines of the sample report.
pub fn lines() -> Vec<String> {
    vec![
        render(&Width(1)),
        render(&Height(2)),
        render(&Depth(3)),
        render_dyn(&Weight(4)),
    ]
}
