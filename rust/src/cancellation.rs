//! Cooperative cancellation shared by Python request and native worker threads.

use std::cell::{Cell, RefCell};
use std::sync::{
    Arc,
    atomic::{AtomicBool, Ordering},
};

thread_local! {
    static CURRENT: RefCell<Option<Arc<AtomicBool>>> = const { RefCell::new(None) };
    static ACTIVE: Cell<bool> = const { Cell::new(false) };
}

pub fn replace(token: Option<Arc<AtomicBool>>) -> Option<Arc<AtomicBool>> {
    ACTIVE.with(|active| active.set(token.is_some()));
    CURRENT.with(|current| current.replace(token))
}

pub fn cancelled() -> bool {
    if !ACTIVE.with(|active| active.get()) {
        return false;
    }
    CURRENT.with(|current| {
        current
            .borrow()
            .as_ref()
            .is_some_and(|token| token.load(Ordering::Relaxed))
    })
}

#[cfg(feature = "python")]
#[pyo3::pyclass(frozen, module = "runmap._routing_native")]
pub struct Cancellation {
    flag: Arc<AtomicBool>,
}

#[cfg(feature = "python")]
#[pyo3::pymethods]
impl Cancellation {
    #[new]
    fn new() -> Self {
        Self {
            flag: Arc::new(AtomicBool::new(false)),
        }
    }

    fn cancel(&self) {
        self.flag.store(true, Ordering::Relaxed);
    }

    #[getter]
    fn is_cancelled(&self) -> bool {
        self.flag.load(Ordering::Relaxed)
    }
}

#[cfg(feature = "python")]
#[pyo3::pyfunction]
pub fn set_cancellation(token: Option<pyo3::PyRef<'_, Cancellation>>) -> Option<Cancellation> {
    replace(token.map(|token| Arc::clone(&token.flag))).map(|flag| Cancellation { flag })
}
