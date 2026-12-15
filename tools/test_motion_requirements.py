"""Portable CLI tests. Fixtures exercise only the VRM/VRMA fields read by check_motion."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest


CHECK = Path(__file__).resolve().parents[1] / ".agents/skills/vrm-portrait-fit/scripts/check_motion.py"


def glb(doc, binary=b""):
    data = json.dumps(doc).encode()
    data += b" " * (-len(data) % 4)
    body = struct.pack("<I4s", len(data), b"JSON") + data
    if binary:
        body += struct.pack("<I4s", len(binary), b"BIN\0") + binary
    return struct.pack("<4sII", b"glTF", 2, len(body)+12) + body


def model(weight=1):
    bind = {"node": 0, "index": 0, "weight": weight}
    preset = {k: {"morphTargetBinds": [bind]} for k in ("blink", "happy")}
    ext = {"specVersion": "1.0", "expressions": {"preset": preset},
           "humanoid": {"humanBones": {"hips": {"node": 0}}}}
    return glb({"extensions": {"VRMC_vrm": ext}, "nodes": [{"mesh": 0}], "accessors": [{}],
                "meshes": [{"primitives": [{"targets": [{"POSITION": 0}]}]}]})


def motion(*clips, duplicate=False):
    # Each animation may omit the channel for a declared expression.
    preset = {name: {"node": i} for i, name in enumerate(("blink", "happy"))}
    ext = {"specVersion": "1.0", "expressions": {"preset": preset}}
    animations, accessors, views, buf = [], [], [], bytearray()

    def add(kind, *values):
        views.append({"buffer": 0, "byteOffset": len(buf), "byteLength": 4*len(values)})
        buf.extend(struct.pack("<" + "f"*len(values), *values))
        accessors.append({"bufferView": len(views)-1, "componentType": 5126, "type": kind, "count": 2})
        return len(accessors)-1

    times = add("SCALAR", 0, 1)
    for clip in clips:
        channels, samplers = [], []
        for name, (start, end) in clip.items():
            target = {"node": preset[name]["node"], "path": "translation"}
            channels.append({"target": target, "sampler": len(samplers)})
            samplers.append({"input": times, "output": add("VEC3", start, 0, 0, end, 0, 0)})
        if duplicate:
            channels.append(channels[0])
        animations.append({"channels": channels, "samplers": samplers})
    return glb({"extensions": {"VRMC_vrm_animation": ext}, "nodes": [{}, {}],
                "animations": animations, "accessors": accessors, "bufferViews": views,
                "buffers": [{"byteLength": len(buf)}]}, buf)


class MotionRequirements(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.write("face.vrm", model())
        self.write("wave.vrma", motion({"blink": (0, 1), "happy": (.3, .3)}))

    def write(self, name, data):
        (self.work / name).write_bytes(data)

    def check(self, expected, *args):
        p = subprocess.run([sys.executable, str(CHECK), *args], cwd=self.work,
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, expected, (args, p.stdout, p.stderr))
        if expected == 2:
            self.assertIn("Unverified:", p.stderr)
            self.assertEqual(p.stdout, "")
        else:
            return json.loads(p.stdout)

    def test_legacy_binding_only(self):
        self.assertEqual(self.check(0, "face.vrm", "--require", "blink")["clips"], [])
        r = self.check(1, "face.vrm", "wave.vrma", "--require", "sad")
        self.assertEqual(r["missingRequired"], ["sad"])
        self.assertNotIn("missingActive", r["clips"][0])
        self.assertNotIn("missingChanging", r["clips"][0])

    def test_positive_constant_and_repeated_options(self):
        args = ("face.vrm", "--require-active", "happy", "wave.vrma",
                "--require-active", "blink", "--require-changing", "blink")
        clip = self.check(0, *args)["clips"][0]
        self.assertEqual(clip["missingActive"], [])
        self.assertEqual(clip["missingChanging"], [])
        clip = self.check(1, *args, "--require-changing", "happy",
                          "--require-changing", "happy")["clips"][0]
        self.assertEqual(clip["missingChanging"], ["happy"])

    def test_every_file_and_animation_zero_and_absent_channel(self):
        self.write("mix.vrma", motion({"blink": (1, .5)}, {"blink": (0, 0)}, {"happy": (1, 0)}))
        r = self.check(1, "face.vrm", "wave.vrma", "mix.vrma", "--require-active", "blink",
                       "--require-active", "blink", "--require-changing", "blink")
        self.assertEqual(r["missingRequired"], [])
        for key in ("missingActive", "missingChanging"):
            self.assertEqual([c[key] for c in r["clips"]], [[], [], ["blink"], ["blink"]])
        statuses = [c["expressions"]["blink"]["status"] for c in r["clips"]]
        self.assertEqual(statuses, ["active", "active", "zero", "no_channel"])

    def test_undeclared_expression(self):
        r = self.check(1, "face.vrm", "wave.vrma", "--require-active", "sad", "--require-changing", "sad")
        self.assertEqual(r["missingRequired"], ["sad"])
        self.assertEqual(r["clips"][0]["missingActive"], ["sad"])
        self.assertEqual(r["clips"][0]["missingChanging"], ["sad"])

    def test_bound_destination_required_even_without_channel(self):
        self.write("empty.vrm", model(weight=0))
        self.write("still.vrma", motion({"happy": (0, 0)}))
        for flag in ("--require-active", "--require-changing"):
            r = self.check(1, "empty.vrm", "still.vrma", flag, "blink")
            self.assertEqual(r["missingRequired"], ["blink"])
            self.assertEqual(r["clips"][0]["missingExpressions"], [])
            r = self.check(1, "empty.vrm", "wave.vrma", flag, "blink")
            self.assertEqual(r["missingRequired"], ["blink"])
            self.assertIn("blink", r["clips"][0]["missingExpressions"])

    def test_unverifiable_inputs(self):
        self.write("bad.vrma", b"not a GLB")
        self.write("none.vrma", motion())
        self.write("dup.vrma", motion({"blink": (0, 1)}, duplicate=True))
        self.check(2, "wave.vrma")
        for flag in ("--require-active", "--require-changing"):
            self.check(2, "face.vrm", flag, "blink")
        for file in ("face.vrm", "bad.vrma", "none.vrma", "dup.vrma"):
            self.check(2, "face.vrm", "wave.vrma", file, "--require-active", "blink")


if __name__ == "__main__":
    unittest.main()
