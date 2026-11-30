"""Analytic checks for the exploratory Gaussian distance solver."""

import math
import unittest

import numpy as np

from runmap.experiments.gaussian_eikonal import (
    polar_table, radial_cost, sample_field, solve_field, upwind_value,
)


class GaussianEikonalTests(unittest.TestCase):
    def test_causal_update(self) -> None:
        self.assertEqual(upwind_value(2, math.inf, 1), 3)
        self.assertEqual(upwind_value(2, 5, 1), 3)
        self.assertAlmostEqual(upwind_value(2, 2, 1), 2 + 1 / math.sqrt(2))

    def test_euclidean_field_refines_and_preserves_reflection(self) -> None:
        errors = []
        for spacing in (0.2, 0.1):
            field = solve_field(1, 0, spacing, 2)
            x, y = np.meshgrid(field.axis, field.axis)
            errors.append(float(np.max(np.abs(field.values - np.hypot(x - 1, y)))))
            np.testing.assert_allclose(field.values, field.values[::-1], atol=1e-12)
            self.assertEqual(float(sample_field(field, np.array([1.]), np.array([0.]))[0]), 0)
        self.assertLess(errors[1], errors[0])

    def test_radial_gaussian_cost_and_table_endpoints(self) -> None:
        field = solve_field(1, 2, 0.05, 2)
        value = float(sample_field(field, np.array([0.]), np.array([0.]))[0])
        self.assertLess(abs(value - radial_cost(0, 1, 2)), 0.03)
        table = polar_table(field, np.array([0., 1.]), np.array([-1., 0., 1.]))
        np.testing.assert_allclose(table[0], table[0, 0])
        self.assertAlmostEqual(float(table[1, -1]), 0)
        self.assertTrue(np.all(np.isfinite(table)))

    def test_domain_and_input_validation(self) -> None:
        for radius, strength, spacing, extent in ((1, -1, .1, 2), (1, 1, 0, 2),
                                                 (1, 1, .1, .5), (math.nan, 1, .1, 2)):
            with self.assertRaises(ValueError):
                solve_field(radius, strength, spacing, extent)
        field = solve_field(0, 0, .2, 1)
        with self.assertRaises(ValueError):
            sample_field(field, np.array([2.]), np.array([0.]))

    def test_centre_goal_matches_exact_radial_metric_under_refinement(self) -> None:
        errors = []
        for spacing in (.2, .1):
            field = solve_field(0, 2, spacing, 2)
            x, y = np.meshgrid(field.axis, field.axis)
            radius = np.hypot(x, y)
            exact = np.array([radial_cost(0, float(r), 2) for r in radius.flat]).reshape(radius.shape)
            errors.append(float(np.max(abs(field.values - exact))))
        self.assertLess(errors[1], errors[0])
        self.assertLess(errors[1], .3)
