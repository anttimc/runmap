"""Verify pedestrian access policies and their effect on graph eligibility."""

from dataclasses import replace
import unittest

from test_routing import graph_document
from runmap.routing.profiles import classify_segments, exploration_profile, forbidden_reason, surface_category
from runmap.routing.graph import build_graph_index


STRICT_ACCESS = {"forbidden_access_values": [
    "no", "private", "destination", "customers", "permit", "delivery",
]}


class MaintainedPathProfileTests(unittest.TestCase):
    def test_seiliniitynreitti_and_wooden_bridge_are_candidates(self) -> None:
        for tags in (
            {"highway": "cycleway", "surface": "unpaved", "foot": "yes", "lit": "no"},
            {"highway": "cycleway", "surface": "unpaved", "foot": "designated",
             "bicycle": "designated"},
            {"highway": "footway", "surface": "wood", "bridge": "yes"},
        ):
            with self.subTest(tags=tags):
                segment = {"tags": tags}
                self.assertIsNone(forbidden_reason(segment, exploration_profile("surfaced")))
                self.assertEqual(surface_category(segment), "other")

    def test_monikko_runner_acceptance_examples(self) -> None:
        cases = (
            ("26153430", {"highway": "cycleway", "foot": "designated", "bicycle": "designated",
                          "piste:type": "nordic", "piste:grooming": "classic+skating", "width": "3"}, None),
            ("23284673", {"highway": "track", "foot": "yes", "surface": "dirt", "width": "3",
                          "mtb:scale": "0", "piste:type": "nordic"}, "surface:dirt"),
            ("762695435", {"highway": "path", "mtb:scale": "0", "piste:type": "nordic"}, "surface:unknown"),
            ("911483885", {"highway": "path", "piste:type": "nordic",
                          "piste:grooming": "classic+skating"}, "surface:unknown"),
        )
        for way_id, tags, reason in cases:
            with self.subTest(way_id=way_id):
                segment = {"osm_way_id": way_id, "tags": tags}
                self.assertEqual(forbidden_reason(segment, exploration_profile("surfaced")), reason)
                self.assertEqual(surface_category(segment), "natural" if way_id == "23284673" else "unknown")

    def test_cycleway_exception_does_not_admit_informal_paths_or_natural_material(self) -> None:
        for highway in ("cycleway", "footway", "path", "track"):
            for surface in ("", "unpaved", "ground", "dirt", "mud", "grass", "sand", "rock"):
                if highway == "cycleway" and surface in {"", "unpaved"}:
                    continue
                with self.subTest(highway=highway, surface=surface):
                    tags = {"highway": highway, "foot": "yes", "surface": surface}
                    self.assertIsNotNone(forbidden_reason({"tags": tags}, exploration_profile("surfaced")))
                    self.assertIsNone(forbidden_reason({"tags": tags}, exploration_profile("all")))

    def test_new_candidates_keep_access_stair_and_direction_restrictions(self) -> None:
        cases = (
            ({"highway": "cycleway"}, "cycleway_without_foot_permission"),
            ({"highway": "cycleway", "foot": "no"}, "foot:no"),
            ({"highway": "cycleway", "foot": "yes", "indoor": "yes"}, "indoor"),
            ({"highway": "cycleway", "surface": "unpaved"}, "cycleway_without_foot_permission"),
            ({"highway": "cycleway", "surface": "unpaved", "foot": "no"}, "foot:no"),
            ({"highway": "footway", "surface": "wood", "access": "private"}, "access:private"),
            ({"highway": "steps", "surface": "wood"}, "highway:steps"),
            ({"highway": "cycleway", "surface": "unpaved", "foot": "yes",
              "foot:forward": "no", "foot:backward": "no"}, "pedestrian_directions"),
        )
        for tags, reason in cases:
            with self.subTest(tags=tags):
                self.assertEqual(forbidden_reason({"tags": tags}, exploration_profile("surfaced")), reason)


class PedestrianAccessProfileTests(unittest.TestCase):
    def test_restricted_generic_and_pedestrian_access_are_excluded(self):
        for key in ("access", "foot"):
            for value in STRICT_ACCESS["forbidden_access_values"]:
                with self.subTest(key=key, value=value):
                    self.assertEqual(forbidden_reason({"tags": {key: value}}, STRICT_ACCESS), f"{key}:{value}")

    def test_explicit_pedestrian_permission_overrides_generic_restriction(self):
        for foot in ("yes", "designated", "permissive", "official"):
            with self.subTest(foot=foot):
                self.assertIsNone(forbidden_reason({"tags": {"access": "private", "foot": foot}}, STRICT_ACCESS))
        self.assertEqual(forbidden_reason({"tags": {"access": "yes", "foot": "destination"}}, STRICT_ACCESS),
                         "foot:destination")

    def test_missing_access_is_allowed_and_tags_are_normalized(self):
        self.assertIsNone(forbidden_reason({"tags": {}}, STRICT_ACCESS))
        self.assertEqual(forbidden_reason({"tags": {"access": " Destination "}}, STRICT_ACCESS), "access:destination")

    def test_restricted_gate_blocks_incident_segments_with_pedestrian_override(self):
        index = build_graph_index(graph_document(
            [(node_id, 24.8 + number * .001, 60.2)
             for number, node_id in enumerate(("a", "b", "c", "e"))],
            [(segment_id, first, second, 100, 0, {})
                for segment_id, first, second in (
                    ("ab", "a", "b"), ("bc", "b", "c"), ("be", "b", "e")
                )], start="a"))
        index = replace(index, nodes=dict(index.nodes))
        index.nodes["b"].update(barrier="gate", access="destination")
        reasons = classify_segments(index, STRICT_ACCESS)
        self.assertEqual(set(reasons), {"ab", "bc", "be"})
        self.assertEqual(reasons["be"], "node:b:access:destination")
        index.nodes["b"]["foot"] = "yes"
        self.assertEqual(classify_segments(index, STRICT_ACCESS), {})


if __name__ == "__main__":
    unittest.main()
