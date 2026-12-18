# SPDX-License-Identifier: GPL-3.0-only

import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(value))


class StorageTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        mock = patch.multiple(
            main,
            SYS=self.root,
            PROC=self.root,
            udev_properties=lambda name: {},
            command=lambda argv: None,
        )
        mock.start()
        self.addCleanup(mock.stop)
        self.block = self.root / "class/block"
        self.block.mkdir(parents=True)
        counters = []
        for index, relative in enumerate(["vda", "vda/vda1", "dm-0", "md0"]):
            disk = self.root / "devices" / relative
            write(disk / "dev", f"8:{index}")
            write(disk / "size", 8192)
            write(disk / "alignment_offset", 0)
            (self.block / disk.name).symlink_to(disk)
            counters.append(f"8 {index} {disk.name} 10 0 20 30 4 0 8 12 0 11 19")
        write(self.root / "diskstats", "\n".join(counters))
        write(
            self.root / "self/mountinfo",
            r"15 10 8:2 / /data\040volume rw - ext4 /dev/dm-0 rw",
        )
        write(self.block / "vda/queue/physical_block_size", 4096)
        write(self.block / "vda/queue/scheduler", "none [mq-deadline] kyber")
        write(self.block / "vda1/partition", 1)
        write(self.block / "vda1/start", 2048)
        write(self.block / "dm-0/dm/uuid", "LVM-example")
        write(self.block / "dm-0/dm/name", "vg-data")
        write(self.block / "dm-0/slaves/vda1", "")
        write(self.block / "md0/md/degraded", 0)
        write(self.block / "md0/md/array_state", "clean")
        self.before = main.discover()
        self.after = copy.deepcopy(self.before)
        self.disk = self.after["devices"]["vda"]

    def run_cli(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(
            io.StringIO()
        ):
            status = main.main(list(args))
        return status, output.getvalue()

    def test_topology(self):
        devices = self.before["devices"]
        self.assertEqual(main.ancestors("dm-0", devices), ["vda1", "vda"])
        self.assertEqual(devices["dm-0"]["mounts"][0]["target"], "/data volume")
        self.assertEqual(devices["dm-0"]["mapper_kind"], "LVM")
        self.assertEqual(main.mapper_kind("CRYPT-LUKS2-test"), "LUKS2")
        self.assertEqual(self.disk["active_scheduler"], "mq-deadline")

    def test_raid_drift(self):
        self.after["devices"]["md0"]["md"].update(degraded="1", array_state="inactive")
        changes = main.compare(self.before, self.after)
        self.assertEqual(
            {change["field"] for change in changes}, {"md.degraded", "md.array_state"}
        )

    def test_monitoring(self):
        write(self.block / "md0/md/degraded", 1)
        status, out = self.run_cli(
            "diagnose", "--severity", "critical", "--fail-on", "warning", "--json"
        )
        self.assertEqual(status, 3)
        self.assertEqual([item["code"] for item in json.loads(out)], ["RAID_DEGRADED"])
        self.assertEqual(
            self.run_cli("diagnose", "--device", "vda", "--fail-on", "warning")[0], 0
        )

    def test_alignment(self):
        write(self.block / "vda1/start", 9)
        status, out = self.run_cli(
            "diagnose", "--severity", "warning", "--fail-on", "warning"
        )
        self.assertEqual(status, 2)
        self.assertIn("PHYSICAL_ALIGNMENT", out)
        self.assertNotIn("PARTITION_ALIGNMENT", out)

    def test_unknown_capacity(self):
        (self.block / "vda/size").unlink()
        status, out = self.run_cli("diagnose")
        self.assertEqual(status, 1)
        self.assertIn("CAPACITY_UNKNOWN", out)
        self.assertNotIn("ZERO_CAPACITY", out)

    def test_zero_capacity(self):
        write(self.block / "vda/size", 0)
        self.assertIn("ZERO_CAPACITY", self.run_cli("diagnose")[1])

    def test_no_sysfs(self):
        with patch.object(main, "SYS", self.root / "absent"):
            with self.assertRaises(FileNotFoundError):
                main.discover()

    def test_snapshot(self):
        path = self.root / "saved.json"
        main.dump(self.before, path)
        self.assertEqual(main.load(path), self.before)
        self.disk["mounts"] = [None]
        main.dump(self.after, path)
        with self.assertRaisesRegex(ValueError, "Invalid mounts"):
            main.load(path)

    def test_transient_mount_ids(self):
        self.after["devices"]["dm-0"]["mounts"][0]["mount_id"] = "500"
        self.assertEqual(main.compare(self.before, self.after), [])

    def test_rates(self):
        self.disk["stats"].update(reads=14, sectors_read=28, read_ms=38)
        rates = main.delta(self.before, self.after, 2)["vda"]
        self.assertEqual(rates["read_iops"], 2)
        self.assertEqual(rates["read_bytes_per_sec"], 2048)
        self.assertEqual(rates["read_latency_ms_estimate"], 2)
        self.assertIsNone(rates["flush_iops"])
        self.assertIsNone(rates["discard_iops"])

    def test_skipped(self):
        self.disk["stats"]["reads"] = 0
        self.after["devices"]["dm-0"]["diskseq"] = "99"
        del self.after["devices"]["md0"]
        rates, skipped = main.filtered_sample(self.before, self.after, 2, None)
        self.assertEqual(list(rates), ["vda1"])
        self.assertIn("reset", skipped["vda"])
        self.assertIn("identity", skipped["dm-0"])
        self.assertIn("removed", skipped["md0"])

    def test_commands(self):
        for command in ["scan", "geometry", "tree", "topology", "details", "diagnose"]:
            with self.subTest(command=command):
                status, out = self.run_cli(command)
                self.assertEqual(status, 0)
                self.assertTrue(out.strip())
        for command in ["sample", "dashboard"]:
            with patch.object(main.time, "sleep"):
                flags = ["--count", "1"] if command == "dashboard" else ["--json"]
                self.assertEqual(self.run_cli(command, *flags)[0], 0)
        path = str(self.root / "snapshot.json")
        self.run_cli("snapshot", path)
        self.assertEqual(
            json.loads(self.run_cli("compare", path, "--json")[1])["changes"], []
        )
        csv = self.root / "devices.csv"
        self.run_cli("csv", "--output", str(csv))
        self.assertIn("vg-data", csv.read_text())

    def test_filter(self):
        status, out = self.run_cli("details", "--device", "^vg-", "--json")
        self.assertEqual(list(json.loads(out)), ["dm-0"])
        with self.assertRaises(ValueError):
            self.run_cli("diagnose", "--device", "[")


if __name__ == "__main__":
    unittest.main()
