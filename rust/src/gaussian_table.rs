//! Embedded upper-half-plane Cartesian estimates, shared by all searches.

use crate::numeric::RoutingError;
use std::sync::OnceLock;

pub struct GaussianTable {
    pub spacing: f64,
    pub x_min: f64,
    pub goal_radius: f64,
    pub strength: f64,
    columns: usize,
    rows: usize,
    inverse_spacing: f64,
    values: Vec<f32>,
}

const INVALID: RoutingError = RoutingError::Invalid("Invalid embedded Gaussian table");
const ENCODED: &[u8] = include_bytes!("../data/gaussian-default.bin");
static TABLE: OnceLock<Result<GaussianTable, &'static str>> = OnceLock::new();

pub fn embedded() -> Result<&'static GaussianTable, RoutingError> {
    TABLE
        .get_or_init(|| decode(ENCODED).map_err(|_| "Invalid embedded Gaussian table"))
        .as_ref()
        .map_err(|message| RoutingError::Invalid(message))
}

fn read<const N: usize>(bytes: &[u8], offset: usize) -> Result<[u8; N], RoutingError> {
    bytes
        .get(offset..offset + N)
        .ok_or(INVALID)?
        .try_into()
        .map_err(|_| INVALID)
}

pub fn decode(bytes: &[u8]) -> Result<GaussianTable, RoutingError> {
    if bytes.get(..8) != Some(b"RMGCT001")
        || u32::from_le_bytes(read(bytes, 8)?) != 1
        || u32::from_le_bytes(read(bytes, 12)?) != 1
        || u32::from_le_bytes(read(bytes, 16)?) != 1
        || u32::from_le_bytes(read(bytes, 20)?) != 24
        || u64::from_le_bytes(read(bytes, 32)?) != 72
    {
        return Err(INVALID);
    }
    let columns = u32::from_le_bytes(read(bytes, 24)?) as usize;
    let rows = u32::from_le_bytes(read(bytes, 28)?) as usize;
    let spacing = f64::from_le_bytes(read(bytes, 40)?);
    let x_min = f64::from_le_bytes(read(bytes, 48)?);
    let goal_radius = f64::from_le_bytes(read(bytes, 56)?);
    let strength = f64::from_le_bytes(read(bytes, 64)?);
    let count = columns.checked_mul(rows).ok_or(INVALID)?;
    let length = count
        .checked_mul(4)
        .and_then(|n| n.checked_add(72))
        .ok_or(INVALID)?;
    if columns < 2
        || rows < 2
        || length != bytes.len()
        || ![spacing, x_min, goal_radius, strength]
            .iter()
            .all(|v| v.is_finite())
        || spacing <= 0.0
        || !(1.0 / spacing).is_finite()
        || x_min >= 0.0
        || goal_radius <= 0.0
        || strength != 2.05
        || (goal_radius - 10.0 / 3.0).abs() > 1e-12
        || !(spacing * (rows - 1) as f64).is_finite()
        || !(x_min + spacing * (columns - 1) as f64).is_finite()
        || x_min + spacing * ((columns - 1) as f64) < goal_radius
        || columns != 2 * rows - 1
        || (x_min + spacing * (rows - 1) as f64).abs() > spacing * 1e-9
    {
        return Err(INVALID);
    }
    let values: Vec<f32> = bytes[72..]
        .chunks_exact(4)
        .map(|chunk| f32::from_le_bytes(chunk.try_into().unwrap()))
        .collect();
    if values.iter().any(|v| !v.is_finite() || *v < 0.0) {
        return Err(INVALID);
    }
    let source_column = (goal_radius - x_min) / spacing;
    if (source_column - source_column.round()).abs() > 1e-9
        || values[source_column.round() as usize] != 0.0
    {
        return Err(INVALID);
    }
    Ok(GaussianTable {
        spacing,
        x_min,
        goal_radius,
        strength,
        columns,
        rows,
        inverse_spacing: 1.0 / spacing,
        values,
    })
}

pub fn sample(table: &GaussianTable, x: f64, y: f64) -> Option<f64> {
    let y = y.abs();
    if !x.is_finite()
        || !y.is_finite()
        || x < table.x_min
        || x > table.x_min + table.spacing * (table.columns - 1) as f64
        || y > table.spacing * (table.rows - 1) as f64
    {
        return None;
    }
    let gx = (x - table.x_min) * table.inverse_spacing;
    let gy = y * table.inverse_spacing;
    let col = (gx as usize).min(table.columns - 2);
    let row = (gy as usize).min(table.rows - 2);
    let dx = (gx - col as f64).clamp(0.0, 1.0);
    let dy = (gy - row as f64).clamp(0.0, 1.0);
    let index = row * table.columns + col;
    let a = table.values[index] as f64;
    let b = table.values[index + 1] as f64;
    let c = table.values[index + table.columns] as f64;
    let d = table.values[index + table.columns + 1] as f64;
    Some((a + dx * (b - a)) * (1.0 - dy) + (c + dx * (d - c)) * dy)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn embedded_symmetry_goal_and_boundaries() {
        let t = embedded().unwrap();
        assert!(sample(t, t.goal_radius, 0.0).unwrap() < 1e-6);
        assert_eq!(sample(t, -2.0, 1.7), sample(t, -2.0, -1.7));
        assert!(sample(t, t.x_min, 0.0).is_some());
        assert!(sample(t, t.x_min - 1e-6, 0.0).is_none());
        assert!(sample(t, 0.0, f64::NAN).is_none());
        let xmax = t.x_min + t.spacing * (t.columns - 1) as f64;
        let ymax = t.spacing * (t.rows - 1) as f64;
        assert_eq!(
            sample(t, xmax, ymax).unwrap(),
            *t.values.last().unwrap() as f64
        );
        assert!(sample(t, 0.0, ymax + 1e-6).is_none());
        assert!(std::ptr::eq(t, embedded().unwrap()));
    }

    #[test]
    fn rejects_truncated_corrupt_and_nonfinite_artifacts() {
        for length in [0, 8, 24, 71, ENCODED.len() - 1] {
            assert!(decode(&ENCODED[..length]).is_err());
        }
        for offset in [0, 8, 12, 16, 20, 24, 28, 32] {
            let mut bytes = ENCODED.to_vec();
            bytes[offset] ^= 255;
            assert!(decode(&bytes).is_err());
        }
        for value in [f32::NAN, f32::INFINITY, -1.0] {
            let mut bytes = ENCODED.to_vec();
            bytes[72..76].copy_from_slice(&value.to_le_bytes());
            assert!(decode(&bytes).is_err());
        }
    }
}
