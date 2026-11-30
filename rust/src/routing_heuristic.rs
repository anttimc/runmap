//! Prepare request frames once; use approximate estimates only for queue ordering.

use crate::chunk_graph::GraphIndex;
use crate::chunk_search::SearchSettings;
use crate::endpoint_overlay::Overlay;
use crate::gaussian_table::{self, GaussianTable};
use crate::landmarks::LandmarkHeuristic;
use crate::numeric::RoutingError;
use crate::routing_cost::ShapeSettings;
use std::sync::Arc;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum HeuristicPolicy {
    Baseline,
    #[default]
    GaussianApproximate,
}

pub fn parse_policy(value: &str) -> Result<HeuristicPolicy, RoutingError> {
    match value {
        "baseline" => Ok(HeuristicPolicy::Baseline),
        "gaussian_approximate" => Ok(HeuristicPolicy::GaussianApproximate),
        _ => Err(RoutingError::Invalid("Unknown routing heuristic policy")),
    }
}

struct GaussianFrame {
    table: &'static GaussianTable,
    centre: (f64, f64),
    basis: (f64, f64),
    radius: f64,
}

pub struct PreparedHeuristic {
    landmarks: Option<LandmarkHeuristic>,
    scale: f64,
    gaussian: Option<GaussianFrame>,
}

fn node_coordinates(graph: &GraphIndex, overlay: &Overlay, node: usize) -> (f64, f64) {
    if node < graph.points.len() {
        graph.points[node]
    } else {
        overlay.points[node - graph.points.len()]
    }
}

fn compute_safe_heuristic_scale(graph: &GraphIndex, overlay: &Overlay, mut scale: f64) -> f64 {
    for edge in &overlay.edges {
        let a = node_coordinates(graph, overlay, edge.source);
        let b = node_coordinates(graph, overlay, edge.target);
        let straight_line_distance = (a.0 - b.0).hypot(a.1 - b.1);
        if straight_line_distance > 0.0 {
            scale = scale.min(edge.length / straight_line_distance);
        }
    }
    scale * (1.0 - 1e-12)
}

fn prepare_gaussian(
    shape: Option<ShapeSettings>,
    goal: (f64, f64),
    table: &'static GaussianTable,
) -> Option<GaussianFrame> {
    let shape = shape?;
    let fields = shape.fields;
    if shape.centre < table.strength || fields.radius <= 0.0 {
        return None;
    }
    let centre = (
        (fields.home.0 + fields.destination.0) / 2.0,
        (fields.home.1 + fields.destination.1) / 2.0,
    );
    let direction = (goal.0 - centre.0, goal.1 - centre.1);
    let distance = direction.0.hypot(direction.1);
    if !distance.is_finite()
        || distance <= 0.0
        || (distance / fields.radius - table.goal_radius).abs() > table.goal_radius * 1e-6
    {
        return None;
    }
    Some(GaussianFrame {
        table,
        centre,
        radius: fields.radius,
        basis: (
            direction.0 / distance / fields.radius,
            direction.1 / distance / fields.radius,
        ),
    })
}

pub fn prepare_heuristic(
    graph: &GraphIndex,
    overlay: &Overlay,
    settings: &SearchSettings,
) -> Result<PreparedHeuristic, RoutingError> {
    let gaussian = if settings.heuristic_policy == HeuristicPolicy::GaussianApproximate {
        let table = gaussian_table::embedded()?;
        overlay.destination.and_then(|goal| {
            prepare_gaussian(
                settings.costs.shape,
                node_coordinates(graph, overlay, goal),
                table,
            )
        })
    } else {
        None
    };
    Ok(PreparedHeuristic {
        scale: compute_safe_heuristic_scale(graph, overlay, settings.heuristic_distance_scale),
        landmarks: settings
            .landmarks
            .as_ref()
            .map(|table| crate::landmarks::prepare_heuristic(Arc::clone(table), graph, overlay)),
        gaussian,
    })
}

fn gaussian_estimate(frame: &GaussianFrame, point: (f64, f64)) -> f64 {
    let dx = point.0 - frame.centre.0;
    let dy = point.1 - frame.centre.1;
    let x = dx * frame.basis.0 + dy * frame.basis.1;
    let y = (dy * frame.basis.0 - dx * frame.basis.1).abs();
    let value = gaussian_table::sample(frame.table, x, y).unwrap_or(0.0) * frame.radius;
    if value.is_finite() { value } else { 0.0 }
}

pub fn estimate_remaining_cost(
    graph: &GraphIndex,
    overlay: &Overlay,
    node: usize,
    context: &PreparedHeuristic,
) -> f64 {
    let Some(target) = overlay.destination else {
        return 0.0;
    };
    if node == target {
        return 0.0;
    }
    let point = node_coordinates(graph, overlay, node);
    let goal = node_coordinates(graph, overlay, target);
    let geometric = context.scale * (point.0 - goal.0).hypot(point.1 - goal.1);
    let baseline = geometric.max(
        context
            .landmarks
            .as_ref()
            .map_or(0.0, |bounds| crate::landmarks::estimate(bounds, node)),
    );
    baseline.max(
        context
            .gaussian
            .as_ref()
            .map_or(0.0, |frame| gaussian_estimate(frame, point)),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::fields::FieldSettings;

    fn shape() -> ShapeSettings {
        ShapeSettings {
            fields: FieldSettings {
                home: (-1000.0, 0.0),
                destination: (1000.0, 0.0),
                radius: 300.0,
                transition_width: 100.0,
                spacing: 10.0,
            },
            centre: 2.054433,
            side: 0.0,
            reuse: 0.0,
            penalize_right: false,
        }
    }

    #[test]
    fn frames_reflect_rotate_and_reject_unsupported_settings() {
        assert_eq!(
            HeuristicPolicy::default(),
            HeuristicPolicy::GaussianApproximate
        );
        let table = gaussian_table::embedded().unwrap();
        let s = shape();
        let forward = prepare_gaussian(Some(s), (1000.0, 0.0), table).unwrap();
        let reverse = prepare_gaussian(Some(s), (-1000.0, 0.0), table).unwrap();
        assert_eq!(
            gaussian_estimate(&forward, (-1000.0, 100.0)),
            gaussian_estimate(&reverse, (1000.0, -100.0))
        );
        assert!(gaussian_estimate(&forward, (-1000.0, 0.0)) > 2000.0);
        assert_eq!(gaussian_estimate(&forward, (10000.0, 0.0)), 0.0);
        assert!(prepare_gaussian(Some(s), (900.0, 0.0), table).is_none());
        assert!(prepare_gaussian(None, (1000.0, 0.0), table).is_none());
        assert!(
            prepare_gaussian(
                Some(ShapeSettings { centre: 2.0, ..s }),
                (1000.0, 0.0),
                table
            )
            .is_none()
        );
        let mut rotated = s;
        rotated.fields.home = (100.0, -800.0);
        rotated.fields.destination = (100.0, 1200.0);
        let frame = prepare_gaussian(Some(rotated), (100.0, 1200.0), table).unwrap();
        assert!(
            (gaussian_estimate(&frame, (0.0, -800.0))
                - gaussian_estimate(&forward, (-1000.0, 100.0)))
            .abs()
                < 1e-9
        );
        assert!(parse_policy("typo").is_err());
    }
}
