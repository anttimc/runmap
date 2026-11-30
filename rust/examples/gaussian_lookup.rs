//! Benchmark experimental Cartesian Gaussian lookups without production integration.

use std::hint::black_box;
use std::path::Path;
use std::time::Instant;

struct Table {
    nx: usize,
    ny: usize,
    spacing: f64,
    inverse_spacing: f64,
    x_min: f64,
    goal: f64,
    multiplier: f64,
    offset: f64,
    values: Vec<f32>,
}

fn load(path: &Path) -> Result<Table, String> {
    let bytes = std::fs::read(path).map_err(|error| error.to_string())?;
    if bytes.len() < 64 || &bytes[..8] != b"GCTEXP01" {
        return Err("Invalid experimental table header".into());
    }
    let nx = u32::from_le_bytes(bytes[8..12].try_into().unwrap()) as usize;
    let ny = u32::from_le_bytes(bytes[12..16].try_into().unwrap()) as usize;
    let scalar = |index: usize| {
        f64::from_le_bytes(bytes[16 + 8 * index..24 + 8 * index].try_into().unwrap())
    };
    if nx < 2
        || ny < 2
        || nx.checked_mul(ny).and_then(|n| n.checked_mul(4)) != Some(bytes.len() - 64)
    {
        return Err("Invalid experimental table dimensions".into());
    }
    let values: Vec<f32> = bytes[64..]
        .chunks_exact(4)
        .map(|value| f32::from_le_bytes(value.try_into().unwrap()))
        .collect();
    let parameters: Vec<f64> = (0..6).map(scalar).collect();
    if parameters.iter().any(|value| !value.is_finite())
        || parameters[0] <= 0.0
        || parameters[2] < 0.0
        || parameters[3] < 0.0
        || !(0.0..=1.0).contains(&parameters[4])
        || parameters[5] < 0.0
        || values
            .iter()
            .any(|value| !value.is_finite() || *value < 0.0)
    {
        return Err("Invalid experimental table values".into());
    }
    Ok(Table {
        nx,
        ny,
        spacing: scalar(0),
        inverse_spacing: 1.0 / scalar(0),
        x_min: scalar(1),
        goal: scalar(2),
        multiplier: scalar(4),
        offset: scalar(5),
        values,
    })
}

fn interpolate(table: &Table, x: f64, y: f64) -> Option<f64> {
    let x_max = table.x_min + (table.nx - 1) as f64 * table.spacing;
    let y_max = (table.ny - 1) as f64 * table.spacing;
    if !x.is_finite() || !y.is_finite() || x < table.x_min || x > x_max || y.abs() > y_max {
        return None;
    }
    let tx = ((x - table.x_min) * table.inverse_spacing).min((table.nx - 1) as f64);
    let ty = (y.abs() * table.inverse_spacing).min((table.ny - 1) as f64);
    let ix = (tx as usize).min(table.nx - 2);
    let iy = (ty as usize).min(table.ny - 2);
    let fx = tx - ix as f64;
    let fy = ty - iy as f64;
    let offset = iy * table.nx + ix;
    let a = f64::from(table.values[offset]);
    let b = f64::from(table.values[offset + 1]);
    let c = f64::from(table.values[offset + table.nx]);
    let d = f64::from(table.values[offset + table.nx + 1]);
    Some((1.0 - fy) * (a + fx * (b - a)) + fy * (c + fx * (d - c)))
}

fn continuous_bound(table: &Table, x: f64, y: f64, raw: f64) -> f64 {
    let x_max = table.x_min + (table.nx - 1) as f64 * table.spacing;
    let y_max = (table.ny - 1) as f64 * table.spacing;
    let boundary = (x - table.x_min).min(x_max - x).min(y_max - y.abs());
    (table.multiplier * (raw - table.offset))
        .min(boundary)
        .max(0.0)
}

fn normalized(point: [f64; 2]) -> [f64; 2] {
    // One precomputed request frame: centre=(385000,6670000), scale=500, angle=.7.
    let dx = point[0] - 385_000.0;
    let dy = point[1] - 6_670_000.0;
    let along = 0.7_f64.cos() / 500.0;
    let across = 0.7_f64.sin() / 500.0;
    [dx * along + dy * across, (dy * along - dx * across).abs()]
}

fn random_points(count: usize) -> Vec<[f64; 2]> {
    let mut state = 20261130_u64;
    let mut random = || {
        state = state.wrapping_mul(6364136223846793005).wrapping_add(1);
        (state >> 11) as f64 / (1_u64 << 53) as f64
    };
    (0..count)
        .map(|_| {
            [
                385_000.0 + (random() * 12.0 - 6.0) * 500.0,
                6_670_000.0 + (random() * 12.0 - 6.0) * 500.0,
            ]
        })
        .collect()
}

fn measure(points: &[[f64; 2]], evaluate: impl Fn([f64; 2]) -> f64) -> (f64, f64, f64) {
    let mut samples = Vec::new();
    let mut checksum = 0.0;
    // First pass warms the table and is excluded; subsequent ordering is fixed.
    for repeat in 0..8 {
        let started = Instant::now();
        let sum: f64 = points.iter().map(|point| evaluate(black_box(*point))).sum();
        let ns = started.elapsed().as_secs_f64() * 1e9 / points.len() as f64;
        checksum = black_box(sum);
        if repeat > 0 {
            samples.push(ns);
        }
    }
    samples.sort_by(f64::total_cmp);
    (samples[3], samples[6], checksum)
}

fn probe(table: &Table) {
    let points = [
        [0.0, 0.0],
        [table.goal, 0.0],
        [-table.goal, 0.0],
        [2.345, -0.678],
        [20.0, 20.0],
        [21.0, 0.0],
        [-21.0, 0.0],
    ];
    println!("[");
    for (index, [x, y]) in points.into_iter().enumerate() {
        let raw = interpolate(table, x, y);
        let bound = raw.map_or(0.0, |value| continuous_bound(table, x, y, value));
        let raw_json = raw.map_or("null".to_string(), |value| value.to_string());
        let comma = if index + 1 == points.len() { "" } else { "," };
        println!("{{\"x\":{x},\"y\":{y},\"raw\":{raw_json},\"bound\":{bound}}}{comma}");
    }
    println!("]");
}

fn main() -> Result<(), String> {
    let path = std::env::args()
        .nth(1)
        .ok_or("Usage: gaussian_lookup TABLE.bin [POINT_COUNT]")?;
    let table = load(Path::new(&path))?;
    if std::env::args().nth(2).as_deref() == Some("--probe") {
        probe(&table);
        return Ok(());
    }
    let count = std::env::args()
        .nth(2)
        .map(|value| value.parse::<usize>())
        .transpose()
        .map_err(|error| error.to_string())?
        .unwrap_or(262_144);
    if count == 0 {
        return Err("Point count must be positive".into());
    }
    let points = random_points(count);
    let goal = [
        385_000.0 + 500.0 * table.goal * 0.7_f64.cos(),
        6_670_000.0 + 500.0 * table.goal * 0.7_f64.sin(),
    ];
    let geometric = |p: [f64; 2]| ((p[0] - goal[0]).powi(2) + (p[1] - goal[1]).powi(2)).sqrt();
    println!(
        "{{\"point_count\":{count},\"table_bytes\":{},\"variants\":[",
        table.values.len() * 4
    );
    for (index, name) in ["geometric", "raw_combined", "continuous_combined"]
        .iter()
        .enumerate()
    {
        let (median, maximum, checksum) = measure(&points, |point| {
            let base = geometric(point);
            if index == 0 {
                return base;
            }
            let [x, y] = normalized(point);
            let Some(raw) = interpolate(&table, x, y) else {
                return base;
            };
            base.max(
                500.0
                    * if index == 1 {
                        raw
                    } else {
                        continuous_bound(&table, x, y, raw)
                    },
            )
        });
        let comma = if index == 2 { "" } else { "," };
        println!(
            "{{\"name\":\"{name}\",\"median_ns_per_node\":{median},\"maximum_ns_per_node\":{maximum},\"checksum\":{checksum}}}{comma}"
        );
    }
    println!("]}}");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn interpolation_reflects_and_falls_back_outside() {
        let table = Table {
            nx: 3,
            ny: 2,
            spacing: 1.0,
            inverse_spacing: 1.0,
            x_min: -1.0,
            goal: 0.0,
            multiplier: 1.0,
            offset: 0.0,
            values: vec![1., 0., 1., 2., 1., 2.],
        };
        assert_eq!(interpolate(&table, 0.0, 0.0), Some(0.0));
        assert_eq!(interpolate(&table, 0.5, -0.5), Some(1.0));
        assert_eq!(interpolate(&table, 1.0, 1.0), Some(2.0));
        assert_eq!(interpolate(&table, 1.001, 0.0), None);
        assert_eq!(continuous_bound(&table, 1.0, 0.5, 3.0), 0.0);
    }
}
