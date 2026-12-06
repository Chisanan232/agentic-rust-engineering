#![no_std]
//! A fixed-capacity ring of the most recent readings.

const CAPACITY: usize = 8;

pub struct Ring {
    slots: [u32; CAPACITY],
    written: usize,
}

impl Ring {
    pub const fn new() -> Self {
        Ring { slots: [0; CAPACITY], written: 0 }
    }

    pub fn push(&mut self, reading: u32) {
        self.slots[self.written % CAPACITY] = reading;
        self.written += 1;
    }

    pub fn latest(&self) -> Option<u32> {
        self.written.checked_sub(1).map(|last| self.slots[last % CAPACITY])
    }
}

impl Default for Ring {
    fn default() -> Self {
        Self::new()
    }
}
