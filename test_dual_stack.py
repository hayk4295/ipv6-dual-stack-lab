import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent


class DualStackCLITests(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads((HERE / "office.example.json").read_text(encoding="utf-8"))

    def run_fixture(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = Path(folder) / "input.json"
            fixture.write_text(json.dumps(self.spec), encoding="utf-8")
            return self.call(fixture)

    def call(self, path):
        return subprocess.run(
            [sys.executable, "-B", str(HERE / "dual_stack.py"), str(path)],
            capture_output=True, text=True, check=False, timeout=5,
        )

    def assert_invalid(self, expected):
        proc = self.run_fixture()
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn(expected, proc.stderr)

    def test_demo(self):
        proc = self.call(HERE / "office.example.json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for evidence in ("6/6", "same LAN desk", "DNS has no AAAA record",
                         "return: inventory has no gateway on services"):
            self.assertIn(evidence, proc.stdout)

    def test_repaired_return_path_breaks_negative_expectation(self):
        self.spec["hosts"]["inventory"]["interfaces"][1]["gateway"] = "2001:db8:2::1"
        proc = self.run_fixture()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("FAIL desk-01@desk -> inventory.example.test IPv6", proc.stdout)
        self.spec["probes"][2]["expect"]["ipv6"] = True
        proc = self.run_fixture()
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_outbound_failed_with_missing_gateway(self):
        del self.spec["hosts"]["desk-01"]["interfaces"][1]["gateway"]
        proc = self.run_fixture()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("outbound: desk-01 has no gateway on desk", proc.stdout)

    def test_wrong_prefix_on_host(self):
        self.spec["hosts"]["desk-01"]["interfaces"][1]["address"] = "2001:db8:1::25/65"
        self.assert_invalid("interface prefix does not match LAN ipv6")

    def test_offlink_default_gateway(self):
        self.spec["hosts"]["desk-01"]["interfaces"][1]["gateway"] = "2001:db8:2::1"
        self.assert_invalid("gateway must be on-link")

    def test_gateway_is_not_a_router(self):
        self.spec["hosts"]["desk-01"]["interfaces"][0]["gateway"] = "192.0.2.50"
        self.assert_invalid("gateway must be a declared routing interface")

    def test_wrong_dns_family(self):
        self.spec["dns"]["portal.example.test"]["AAAA"] = "198.51.100.20"
        self.assert_invalid("AAAA: address family mismatch")

    def test_wrong_dns_owner(self):
        self.spec["dns"]["portal.example.test"]["AAAA"] = "2001:db8:2::60"
        self.assert_invalid("AAAA: address not assigned to portal")

    def test_overlapping_lans(self):
        self.spec["lans"]["services"]["ipv6"] = "2001:db8:1:0:8000::/65"
        self.assert_invalid("overlaps LAN desk ipv6")

    def test_duplicate_address(self):
        self.spec["hosts"]["inventory"]["interfaces"][0]["address"] = "198.51.100.20/24"
        self.assert_invalid("duplicate address")

    def test_ipv4_network_address_is_not_endpoint(self):
        self.spec["hosts"]["legacy-printer"]["interfaces"][0]["address"] = "192.0.2.0/24"
        self.assert_invalid("IPv4 network/broadcast address is not a host")

    def test_expectations_are_paired_and_boolean(self):
        del self.spec["probes"][0]["expect"]["ipv6"]
        self.assert_invalid("expect needs both ipv4 and ipv6 booleans")


if __name__ == "__main__":
    unittest.main()
