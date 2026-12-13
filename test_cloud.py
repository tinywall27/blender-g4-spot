import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cloud


class Cloud(unittest.TestCase):
    def test_policy(self):
        for gpu in ("L4", "T4"):
            a = SimpleNamespace(
                entry="scene.py", first=1, last=300, gpu=gpu, retry=0, minutes=30
            )
            j = cloud.config(a, "test", "abc")
            t = j["taskGroups"][0]
            self.assertEqual(t["taskCount"], 1)
            self.assertEqual(t["taskSpec"]["maxRunDuration"], "1800s")
            self.assertEqual(t["taskSpec"]["maxRetryCount"], 0)
            self.assertTrue(j["allocationPolicy"]["instances"][0]["installGpuDrivers"])
            if os.name != "nt":
                subprocess.run(["bash", "-n"], input=cloud.BOOT, text=True, check=True)

    @patch("cloud.gc")
    def test_cancel_command(self, gc):
        cloud.cancel("job")
        gc.assert_called_once_with(
            "batch", "jobs", "delete", "job", cloud.LOCATION, "--quiet"
        )

    def test_zones(self):
        a = SimpleNamespace(
            entry="scene.py", first=1, last=300, gpu="L4", retry=0, minutes=30, zone="f"
        )
        with self.assertRaises(SystemExit):
            cloud.config(a, "test", "sha")
        a.gpu = "CPU"
        j = cloud.config(a, "test", "sha")["allocationPolicy"]
        self.assertFalse(j["instances"][0]["installGpuDrivers"])
        self.assertEqual(j["location"]["allowedLocations"], ["zones/us-central1-f"])
        with patch.object(cloud, "REGION", "us-east1"):
            a.zone = "b"
            a.gpu = "L4"
            self.assertEqual(
                cloud.config(a, "test", "sha")["allocationPolicy"]["location"][
                    "allowedLocations"
                ],
                ["zones/us-east1-b"],
            )

    def test_archive(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "in"
            root.mkdir()
            for file in ["s.blend", "c.mov", "a.py", ".env"]:
                (root / file).touch()
            out = Path(d) / "out.zip"
            cloud.pack(root, "s.blend", out)
            with zipfile.ZipFile(out) as z:
                self.assertEqual(
                    sorted(i for i in z.namelist() if i.startswith("input/")),
                    ["input/a.py", "input/c.mov", "input/s.blend"],
                )
            for name in ["secret.json", "service.pem"]:
                (root / name).touch()
                with self.assertRaises(SystemExit):
                    cloud.pack(root, "s.blend", out)
                (root / name).unlink()
            try:
                (root / "link.py").symlink_to(root / "a.py")
            except OSError:
                self.skipTest("Symlinks unavailable")
            with self.assertRaises(SystemExit):
                cloud.pack(root, "s.blend", out)

    @patch("cloud.cancel")
    def test_timeout(self, cancel):
        with self.assertRaises(SystemExit):
            cloud.watch("job", "run", 0)
        cancel.assert_called_once_with("job")

    @patch("cloud.gc")
    def test_zero(self, gc):
        gc.return_value = json.dumps(
            {"quotas": [{"metric": "GPUS_ALL_REGIONS", "limit": 0, "usage": 0}]}
        )
        with self.assertRaises(SystemExit):
            cloud.quota("L4")

    @patch("cloud.gc")
    def test_approval(self, gc):
        with (
            patch.object(sys, "argv", ["cloud.py", "submit"]),
            self.assertRaises(SystemExit),
        ):
            cloud.main()
        gc.assert_not_called()


class G4(unittest.TestCase):
    def test_config(self):
        a = SimpleNamespace(
            entry="scene.py", first=1, last=10, gpu="G4", retry=0, minutes=10
        )
        j = cloud.config(a, "test", "sha")
        i = j["allocationPolicy"]["instances"][0]
        self.assertFalse(i["installGpuDrivers"])
        self.assertEqual(i["policy"]["machineType"], "g4-standard-48")
        self.assertEqual(i["policy"]["provisioningModel"], "STANDARD")
        self.assertEqual(i["policy"]["bootDisk"]["type"], "hyperdisk-balanced")
        self.assertEqual(j["taskGroups"][0]["taskSpec"]["maxRunDuration"], "600s")
        self.assertEqual(
            j["allocationPolicy"]["location"]["allowedLocations"],
            ["zones/us-central1-" + z for z in "bcf"],
        )
        a.zone = "a"
        with self.assertRaises(SystemExit):
            cloud.config(a, "test", "sha")

    def test_limit(self):
        family = {"gpu_family": "NVIDIA_RTX_PRO_6000"}
        rows = [
            {
                "dimensions": family,
                "applicableLocations": ["us-central1"],
                "details": {"value": "1"},
            }
        ]
        self.assertEqual(cloud.g4_limit(rows, "us-central1"), 1)
        self.assertEqual(cloud.g4_limit(rows, "us-east1"), 0)
        rows.append({"dimensions": dict(family, region="us-central1"), "details": {}})
        self.assertEqual(cloud.g4_limit(rows, "us-central1"), 0)

    @patch("cloud.gc")
    def test_no_upload(self, gc):
        gc.return_value = '{"dimensionsInfos":[]}'
        with (
            patch.object(
                sys, "argv", ["cloud.py", "submit", "--gpu", "G4", "--approve", "1.21"]
            ),
            self.assertRaises(SystemExit),
        ):
            cloud.main()
        self.assertEqual(gc.call_count, 1)
        self.assertEqual(gc.call_args.args[0], "quotas")

    @patch("cloud.gc")
    def test_cap(self, gc):
        with (
            patch.object(
                sys,
                "argv",
                [
                    "cloud.py",
                    "submit",
                    "--gpu",
                    "G4",
                    "--minutes",
                    "30",
                    "--approve",
                    "2",
                ],
            ),
            self.assertRaises(SystemExit),
        ):
            cloud.main()
        gc.assert_not_called()

    def test_spot_default(self):
        import io

        with (
            patch.object(sys, "argv", ["cloud.py", "plan"]),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            cloud.main()
        raw = out.getvalue()
        self.assertIn("estimated USD 0.804", raw)
        spec = json.loads(raw[raw.index("{") :])
        vm = spec["allocationPolicy"]["instances"][0]
        self.assertEqual(vm["policy"]["provisioningModel"], "SPOT")
        self.assertEqual(vm["policy"]["machineType"], "g4-standard-48")
        task = spec["taskGroups"][0]["taskSpec"]
        self.assertEqual(task["maxRetryCount"], 0)
        self.assertEqual(task["maxRunDuration"], "1200s")
        self.assertEqual(task["environment"]["variables"]["DEVICE"], "G4")

    def test_spot_limit(self):
        rows = [{"applicableLocations": ["us-central1"], "details": {"value": "1"}}]
        self.assertEqual(cloud.spot_limit(rows, "us-central1"), 1)
        self.assertEqual(cloud.spot_limit(rows, "us-east1"), 0)
        rows.append({"dimensions": {"region": "us-central1"}, "details": {}})
        self.assertEqual(cloud.spot_limit(rows, "us-central1"), 0)

    def test_asia(self):
        import io

        for region, zones, cost in [
            ("asia-southeast1", "ab", 0.909),
            ("asia-northeast1", "b", 0.854),
        ]:
            with (
                patch.object(cloud, "REGION", region),
                patch.object(cloud, "LOCATION", "--location=" + region),
                patch.object(sys, "argv", ["cloud.py", "plan", "--region", region]),
                patch("sys.stdout", new_callable=io.StringIO) as out,
            ):
                cloud.main()
            raw = out.getvalue()
            self.assertIn(f"estimated USD {cost}", raw)
            spec = json.loads(raw[raw.index("{") :])
            self.assertEqual(
                spec["allocationPolicy"]["location"]["allowedLocations"],
                ["zones/" + region + "-" + z for z in zones],
            )
            self.assertFalse(
                spec["allocationPolicy"]["instances"][0]["installGpuDrivers"]
            )
            self.assertEqual(
                spec["taskGroups"][0]["taskSpec"]["maxRunDuration"], "900s"
            )


class Portable(unittest.TestCase):
    def test_offline(self):
        with (
            patch.object(cloud, "PROJECT", "offline-plan"),
            patch("cloud.sp.check_output") as execute,
        ):
            with self.assertRaises(SystemExit):
                cloud.gc("compute", "instances", "list")
            execute.assert_not_called()

    def test_windows_cli(self):
        with (
            patch.object(cloud, "PROJECT", "example-project"),
            patch.object(cloud.os, "name", "nt"),
            patch("cloud.shutil.which", return_value="gcloud.cmd") as locate,
            patch("cloud.sp.check_output", return_value="ok") as execute,
        ):
            self.assertEqual(cloud.gc("version"), "ok")
            locate.assert_called_once_with("gcloud.cmd")
            self.assertEqual(
                execute.call_args.kwargs["env"]["CLOUDSDK_CORE_PROJECT"],
                "example-project",
            )

    def test_portable_zip(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "input"
            root.mkdir()
            scene = root / "scene.py"
            scene.write_bytes(b"pass")
            a, b = Path(d) / "first.zip", Path(d) / "next.zip"
            cloud.pack(root, "scene.py", a)
            os.utime(scene, (1000000000, 1000000000))
            cloud.pack(root, "scene.py", b)
            self.assertEqual(a.read_bytes(), b.read_bytes())
            with zipfile.ZipFile(a) as z:
                self.assertNotIn(b"\r", z.read("worker.sh"))


if __name__ == "__main__":
    unittest.main()
