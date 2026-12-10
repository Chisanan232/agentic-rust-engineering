#![no_std]

/// Clamps a sensor reading to the range the actuator accepts.
pub fn clamp_reading(raw: i32) -> i32 {
    raw.clamp(0, 1000)
}
