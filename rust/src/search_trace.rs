//! Opt-in diagnostic capture of physical segments examined from expanded states.

#[cfg(not(feature = "search-tracing"))]
#[inline(always)]
pub fn record(_segment: impl FnOnce() -> i64) {}

#[cfg(feature = "search-tracing")]
use std::{cell::RefCell, collections::HashSet};

#[cfg(feature = "search-tracing")]
thread_local! {
    static SEGMENTS: RefCell<Option<HashSet<i64>>> = const { RefCell::new(None) };
}

#[cfg(feature = "search-tracing")]
#[cfg_attr(not(feature = "python"), allow(dead_code))]
pub fn begin() {
    SEGMENTS.with(|segments| *segments.borrow_mut() = Some(HashSet::new()));
}

#[cfg(feature = "search-tracing")]
pub fn record(segment: impl FnOnce() -> i64) {
    SEGMENTS.with(|segments| {
        if let Some(values) = segments.borrow_mut().as_mut() {
            values.insert(segment());
        }
    });
}

#[cfg(feature = "search-tracing")]
#[cfg_attr(not(feature = "python"), allow(dead_code))]
pub fn finish() -> Vec<i64> {
    SEGMENTS.with(|segments| {
        let mut values: Vec<i64> = segments
            .borrow_mut()
            .take()
            .unwrap_or_default()
            .into_iter()
            .collect();
        values.sort_unstable();
        values
    })
}

#[cfg(all(test, feature = "search-tracing"))]
mod tests {
    use super::*;

    #[test]
    fn capture_is_optional_deduplicated_reset_and_thread_local() {
        record(|| panic!("inactive capture must not evaluate identifiers"));
        begin();
        record(|| 9);
        record(|| 3);
        record(|| 9);
        std::thread::spawn(|| {
            begin();
            record(|| 12);
            assert_eq!(finish(), vec![12]);
        })
        .join()
        .unwrap();
        assert_eq!(finish(), vec![3, 9]);
        assert!(finish().is_empty());
        begin();
        record(|| 1);
        begin();
        assert!(finish().is_empty());
    }
}
