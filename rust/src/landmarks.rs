//! Conservative directed ALT bounds over request-local rows of float32 tables.

use crate::chunk_graph::GraphIndex;
use crate::endpoint_overlay::Overlay;
use crate::numeric::RoutingError;
use std::sync::Arc;
use std::time::Instant;

pub struct LandmarkTable {
    pub count: usize,
    values: Vec<f32>,
    errors: Vec<f64>,
}

#[derive(Clone, Copy, Debug)]
struct Interval {
    low: f64,
    high: f64,
}

const UNREACHED: Interval = Interval {
    low: f64::INFINITY,
    high: f64::INFINITY,
};

fn rounding_margin(value: f64) -> f64 {
    8.0 * f64::EPSILON * value.abs().max(1.0)
}

pub fn decode_table(
    bytes: &[u8],
    count: usize,
    nodes: usize,
    errors: Vec<f64>,
    deadline: Option<Instant>,
) -> Result<LandmarkTable, RoutingError> {
    if !(1..=32).contains(&count)
        || errors.len() != 2 * count
        || errors.iter().any(|e| !e.is_finite() || *e < 0.0)
        || nodes.checked_mul(count).and_then(|n| n.checked_mul(8)) != Some(bytes.len())
    {
        return Err(RoutingError::Invalid(
            "Invalid landmark table shape or errors",
        ));
    }
    let mut values = Vec::with_capacity(bytes.len() / 4);
    for batch in bytes.chunks(4096 * 4) {
        crate::chunk_search::check_deadline(deadline)?;
        for bytes in batch.chunks_exact(4) {
            let value = f32::from_le_bytes(bytes.try_into().unwrap());
            if value.is_nan() || value < 0.0 || (value != f32::INFINITY && value > f32::MAX / 2.0) {
                return Err(RoutingError::Invalid("Invalid landmark distance"));
            }
            values.push(if value == 0.0 { 0.0 } else { value });
        }
    }
    Ok(LandmarkTable {
        count,
        values,
        errors,
    })
}

pub fn table_bytes(table: &LandmarkTable) -> usize {
    table.values.capacity() * 4 + table.errors.capacity() * 8 + std::mem::size_of::<LandmarkTable>()
}

fn table_row(table: &LandmarkTable, node: usize, landmark: usize) -> [Interval; 2] {
    std::array::from_fn(|direction| {
        let value = table.values[(node * table.count + landmark) * 2 + direction];
        if value == f32::INFINITY {
            return UNREACHED;
        }
        // A full adjacent-float interval encloses nearest-rounded encoding.
        let low = if value == 0.0 {
            0.0
        } else {
            f32::from_bits(value.to_bits() - 1) as f64
        };
        let high = f32::from_bits(value.to_bits() + 1) as f64;
        let error = table.errors[landmark * 2 + direction];
        Interval {
            low: (low - error - rounding_margin(low)).max(0.0),
            high: high + error + rounding_margin(high + error),
        }
    })
}

pub struct LandmarkHeuristic {
    table: Arc<LandmarkTable>,
    base_nodes: usize,
    extra: Vec<[Interval; 2]>,
    target: Vec<[Interval; 2]>,
}

pub fn prepare_heuristic(
    table: Arc<LandmarkTable>,
    graph: &GraphIndex,
    overlay: &Overlay,
) -> LandmarkHeuristic {
    let count = table.count;
    let mut result = LandmarkHeuristic {
        table,
        base_nodes: graph.node_ids.len(),
        extra: vec![[UNREACHED; 2]; overlay.points.len() * count],
        target: Vec::new(),
    };
    // Retain relaxed base arcs and connect virtual nodes using all directed
    // split arcs, ignoring request restrictions. Splits cannot shorten the
    // relaxed full-segment arc, so existing base distances remain valid.
    for _ in 0..=overlay.points.len() {
        for edge in &overlay.edges {
            for landmark in 0..count {
                if edge.target >= result.base_nodes {
                    let from = heuristic_row(&result, edge.source, landmark)[0];
                    relax(&mut result, edge.target, landmark, 0, from, edge.length);
                }
                if edge.source >= result.base_nodes {
                    let to = heuristic_row(&result, edge.target, landmark)[1];
                    relax(&mut result, edge.source, landmark, 1, to, edge.length);
                }
            }
        }
    }
    if let Some(target) = overlay.destination {
        result.target = (0..count)
            .map(|l| heuristic_row(&result, target, l))
            .collect();
    }
    result
}

fn heuristic_row(state: &LandmarkHeuristic, node: usize, landmark: usize) -> [Interval; 2] {
    if node < state.base_nodes {
        table_row(&state.table, node, landmark)
    } else {
        state.extra[(node - state.base_nodes) * state.table.count + landmark]
    }
}

fn relax(
    state: &mut LandmarkHeuristic,
    node: usize,
    landmark: usize,
    direction: usize,
    previous: Interval,
    length: f64,
) {
    if !previous.high.is_finite() {
        return;
    }
    let low = previous.low + length;
    let high = previous.high + length;
    let row = &mut state.extra[(node - state.base_nodes) * state.table.count + landmark][direction];
    row.low = row.low.min((low - rounding_margin(low)).max(0.0));
    row.high = row.high.min(high + rounding_margin(high));
}

pub fn estimate(state: &LandmarkHeuristic, node: usize) -> f64 {
    let mut best: f64 = 0.0;
    for (landmark, target) in state.target.iter().enumerate() {
        let row = heuristic_row(state, node, landmark);
        for (lower, upper) in [(target[0].low, row[0].high), (row[1].low, target[1].high)] {
            if lower.is_finite() && upper.is_finite() {
                best = best.max(lower - upper - rounding_margin(lower.abs() + upper.abs()));
            }
        }
    }
    best
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn encoding_intervals_cover_values_near_rounding_boundaries() {
        for value in [-0.0, 0.0, 0.00000001, 100.000003, 100000.003, 1000000.031] {
            let encoded = (value as f32).to_le_bytes();
            let table =
                decode_table(&[encoded, encoded].concat(), 1, 1, vec![0.0; 2], None).unwrap();
            let interval = table_row(&table, 0, 0)[0];
            assert!(interval.low <= value && value <= interval.high);
        }
    }

    #[test]
    fn malformed_values_and_shapes_are_rejected() {
        for value in [f32::NAN, -1.0, f32::NEG_INFINITY] {
            assert!(
                decode_table(&value.to_le_bytes().repeat(2), 1, 1, vec![0.0; 2], None).is_err()
            );
        }
        assert!(decode_table(&[], 33, 0, vec![0.0; 66], None).is_err());
        assert!(decode_table(&[], 1, 1, vec![0.0; 2], None).is_err());
    }

    #[test]
    fn subtraction_stays_admissible_across_float32_rounding_boundaries() {
        let near = 100000.0038_f64;
        let far = 100000.0041_f64;
        assert!((far as f32 - near as f32) as f64 > far - near);
        for values in [
            [near, f64::INFINITY, far, f64::INFINITY],
            [f64::INFINITY, far, f64::INFINITY, near],
        ] {
            let bytes: Vec<u8> = values
                .iter()
                .flat_map(|v| (*v as f32).to_le_bytes())
                .collect();
            let table = Arc::new(decode_table(&bytes, 1, 2, vec![0.0; 2], None).unwrap());
            let target = vec![table_row(&table, 1, 0)];
            let heuristic = LandmarkHeuristic {
                table,
                base_nodes: 2,
                extra: Vec::new(),
                target,
            };
            assert!(estimate(&heuristic, 0) <= far - near);
            assert_eq!(estimate(&heuristic, 1), 0.0);
        }
    }
}
