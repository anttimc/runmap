//! Numerical routing and field-integration kernels with optional Python bindings.

pub mod cancellation;
pub mod chunk_graph;
pub mod chunk_search;
pub mod endpoint_overlay;
pub mod environment_cost;
pub mod fields;
pub mod gaussian_table;
pub mod landmarks;
pub mod numeric;
mod profiling;
pub mod routing_cost;
pub mod routing_heuristic;
pub mod routing_input;
mod search_trace;
pub mod signal_cost;

#[cfg(feature = "python")]
mod native_graph;

#[cfg(feature = "python")]
mod bindings;
