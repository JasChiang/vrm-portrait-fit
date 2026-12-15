"""Synthetic regression tests. No original art, model or external service required."""
import importlib.util
from pathlib import Path
import unittest


def load(name):
    path = Path(__file__).resolve().parents[1] / ".agents/skills/vrm-portrait-fit/scripts"
    spec = importlib.util.spec_from_file_location(name, path / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


contour, response, camera = map(load, ("contour_plan", "check_response", "compare_cameras"))


class PortraitGuides(unittest.TestCase):
    def setUp(self):
        self.plan = {"views": [
            dict(name="front", angle=0, use="fit", calibration="upright",
                 fit={"front_edge": dict(points=[[9, 2], [4, 4]], axis="y", controls="width")}),
            dict(name="side", angle=90, use="fit", calibration="right profile",
                 fit={role: dict(points=[[1, 3], [2, 1], [4, 2]], axis="x", controls=role)
                      for role in ("profile", "ear_root", "jaw")}),
            dict(name="turn", angle=43, use="holdout", calibration="unused oblique")]}
        p = dict(id="turn", part="head", measure="seam")
        self.probe = dict(controls=[dict(p, min_gain=.5, max_gain=1.5, max_drift=.05)])
        self.rows = [dict(p, step=t, before=9, after=9+t, drift=.01, moved=4) for t in (-1, 1)]
        self.project = dict(reference=dict(a=[2, 3], b=[8, 3], eye=[8, 5]),
                            anchors=dict(a=1, b=.5), checks=["eye"],
                            views=dict(turn=dict(a=[0, 0], b=[3, 0], eye=[3, 2])))

    def test_contour_axes_and_turn(self):
        result = contour.validate(self.plan)
        self.assertNotIn("turn", result)
        self.assertEqual(result["front"]["front_edge"][0], [2, 9, -2.5])
        self.assertEqual(result["side"]["jaw"][1], [2, 1, 0])

    def test_no_jaw_or_unusable_axis(self):
        fit = self.plan["views"][1]["fit"]
        line = fit.pop("jaw")
        with self.assertRaises(ValueError):
            contour.validate(self.plan)
        for points in ([[2, 1], [2, 8]], [[1, 3], [2, False]], [[2, 1], [0, 8]]):
            fit["jaw"] = dict(line, points=points)
            with self.assertRaises(ValueError):
                contour.validate(self.plan)

    def test_holdout_cannot_be_a_fit_angle_or_have_controls(self):
        turn = self.plan["views"][2]
        for angle in (0, 360, -270):
            turn.update(angle=angle)
            with self.assertRaises(ValueError):
                contour.validate(self.plan)
        turn.update(angle=30, fit={"jaw": {}})
        with self.assertRaises(ValueError):
            contour.validate(self.plan)

    def test_two_signed_displacements(self):
        self.assertTrue(response.check(self.probe, dict(rows=self.rows))["passed"])
        for rows in (self.rows[:1], self.rows * 2, []):
            self.assertFalse(response.check(self.probe, dict(rows=rows))["passed"])
        for bad in (dict(after=None), dict(after=9), dict(after=8), dict(after=13),
                    dict(moved=0), dict(moved=True), dict(part="hair"), dict(before=8),
                    dict(drift=.08), dict(step=0)):
            rows = [self.rows[0], dict(self.rows[1], **bad)]
            self.assertFalse(response.check(self.probe, dict(rows=rows))["passed"], bad)

    def test_independent_framing(self):
        view = camera.compare(self.project)["views"]["turn"]
        self.assertGreater(view["raw"]["anchor_rms"], 0)
        fit = view["framed"]
        self.assertEqual(fit["scale"], 2)
        self.assertEqual(fit["offset"], [2, 3])
        self.assertEqual(fit["check_rms"], 2)
        self.project["reference"]["eye"] = [45, 67]
        other = camera.compare(self.project)["views"]["turn"]["framed"]
        for k in ("scale", "offset", "anchor_rms"):
            self.assertEqual(other[k], fit[k])
        self.assertGreater(other["check_rms"], fit["check_rms"])

    def test_no_leakage_hidden_or_degenerate_landmarks(self):
        for checks in (["eye", "a"], ["eye", "eye"], [], ["occluded"]):
            with self.assertRaises(ValueError):
                camera.compare(dict(self.project, checks=checks))
        xy = self.project["views"]["turn"]
        for b in (None, [0, 0], [-1, 0], [True, 1], [float("nan"), 4]):
            xy["b"] = b
            with self.assertRaises(ValueError):
                camera.compare(self.project)
