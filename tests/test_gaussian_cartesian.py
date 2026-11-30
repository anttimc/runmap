"""Check Cartesian geometry and continuous bounds against analytic metrics."""

from pathlib import Path
import struct
import tempfile
import unittest

import numpy as np

from runmap.experiments.gaussian_cartesian_lookup import (
    choose_continuous_correction, continuous_bound, extract_table,
    goal_radius_correction, interpolate, transform_points, write_table,
)
from runmap.experiments.gaussian_eikonal import radial_cost, solve_field


class CartesianGaussianTests(unittest.TestCase):
    def test_frame_translation_rotation_scaling_and_return_reuse(self) -> None:
        points = np.array([[100., 200.], [100., 206.], [104., 198.]])
        forward = transform_points(points, (100, 200), (100, 206), 2)
        backward = transform_points(points, (100, 200), (100, 194), 2)
        np.testing.assert_allclose(forward, [[0, 0], [3, 0], [-1, 2]])
        np.testing.assert_allclose(backward, forward * [-1, 1])

    def test_goal_and_centre_remain_grid_nodes_after_decimation(self) -> None:
        field = solve_field(10/3, 2.05, .1, 4, alignment_multiple=8)
        for stride in (2, 4, 8):
            table = extract_table(field, stride)
            values, inside = interpolate(table, np.array([[10/3, 0.], [0., 0.]]))
            self.assertTrue(np.all(inside))
            self.assertLess(values[0], 1e-12)
        with self.assertRaises(ValueError):
            extract_table(field, 7)

    def test_continuous_correction_is_below_exact_centred_metric(self) -> None:
        field = solve_field(0, 2.05, .1, 4)
        table = extract_table(field, 1)
        rng = np.random.default_rng(41)
        points = rng.uniform(-4.1, 4.1, (2000, 2))
        adjusted, _ = choose_continuous_correction(table, points)
        bound = continuous_bound(adjusted, points)
        exact = np.array([radial_cost(0, float(r), 2.05) for r in np.linalg.norm(points, axis=1)])
        self.assertTrue(np.all(bound <= exact + 1e-10))
        self.assertTrue(np.all(bound >= 0))
        edge = np.array([[4., 0.], [-4., 1.], [0., -4.], [4.01, 0.]])
        np.testing.assert_allclose(continuous_bound(adjusted, edge), 0, atol=1e-12)

    def test_zero_strength_bound_never_exceeds_euclidean_distance(self) -> None:
        field = solve_field(1, 0, .1, 3)
        points = np.random.default_rng(2).uniform(-3, 3, (3000, 2))
        adjusted, _ = choose_continuous_correction(extract_table(field, 1), points)
        exact = np.hypot(points[:, 0] - 1, points[:, 1])
        self.assertTrue(np.all(continuous_bound(adjusted, points) <= exact + 1e-10))

    def test_goal_transport_with_exact_same_ray_costs(self) -> None:
        field = solve_field(1, 2.05, .1, 4)
        points = np.column_stack((np.linspace(0, 3, 101), np.zeros(101)))
        table, _ = choose_continuous_correction(extract_table(field, 1), points)
        for goal in (.5, 1.25, 2.):
            bound = np.maximum(continuous_bound(table, points)
                               - goal_radius_correction(goal, 1, 2.05), 0)
            exact = np.array([radial_cost(float(x), goal, 2.05) for x in points[:, 0]])
            self.assertTrue(np.all(bound <= exact + 1e-10))

    def test_export_is_versioned_little_endian_float32(self) -> None:
        table = extract_table(solve_field(1, 2.05, .2, 2), 1)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "table.bin"
            write_table(table, path)
            data = path.read_bytes()
        magic, nx, ny, *_ = struct.unpack("<8sII6d", data[:64])
        self.assertEqual(magic, b"GCTEXP01")
        self.assertEqual((ny, nx), table.values.shape)
        self.assertEqual(len(data), 64 + table.values.nbytes)


if __name__ == "__main__":
    unittest.main()
