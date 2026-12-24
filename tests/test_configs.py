"""Runs on every OS: python3 -m unittest discover tests"""
import json, os, re, stat, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "client")]
import client

INFO = {"browse_key": "00000000-0000-4000-8000-000000000001", "private_key": "00000000-0000-4000-8000-000000000002",
        "path": "/test", "dns": "100.64.0.5", "services": [["100.64.0.5", 443]], "public_ip": "203.0.113.10",
        "host": "example.com"}


class Configs(unittest.TestCase):
    def test_keys_are_separate(self):
        self.assertNotIn(INFO["private_key"], json.dumps(client.proxy_config(INFO, "203.0.113.1")))
        self.assertNotIn(INFO["browse_key"], json.dumps(client.system_config(INFO, "203.0.113.1")))

    def test_certificate_is_verified_by_default(self):
        self.assertFalse(client.proxy_config(INFO, "203.0.113.1")["outbounds"][0]["tls"]["insecure"])
        self.assertFalse(client.system_config(INFO, "203.0.113.1")["outbounds"][0]["tls"]["insecure"])

    def test_proxy_is_local_only(self):
        self.assertEqual(client.proxy_config(INFO, "203.0.113.1")["inbounds"][0]["listen"], "127.0.0.1")

    def test_service_rule_comes_before_private_rule(self):
        rules = client.system_config(INFO, "203.0.113.1")["route"]["rules"]
        service = next(i for i, r in enumerate(rules) if r.get("port") == [443])
        self.assertLess(service, next(i for i, r in enumerate(rules) if r.get("ip_is_private")))

    def test_files_are_private(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.json"
            client.write_private(p, {})
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)


@unittest.skipIf(os.name == "nt", "server code is Linux only")
class Server(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(ROOT / "server"))
        import setup
        self.s = setup

    def test_only_private_key_reaches_services(self):
        c = self.s.xray_config(self.s.new_state("1.1.1.1", [["10.0.0.5", 443]], "203.0.113.10"))
        rules = c["routing"]["rules"]
        self.assertEqual(rules[0]["user"], ["private"])
        self.assertEqual(rules[1]["outboundTag"], "block")
        self.assertIn("203.0.113.10/32", rules[1]["ip"])
        self.assertEqual(c["inbounds"][0]["listen"], "127.0.0.1")

    def test_loopback_service_is_refused(self):
        with self.assertRaises(SystemExit):
            self.s.parse_service("127.0.0.1:22")

    def test_keys_are_random(self):
        a, b = (self.s.new_state("1.1.1.1", [], "") for _ in range(2))
        self.assertEqual(len({a["browse_key"], a["private_key"], b["browse_key"], b["private_key"]}), 4)


if __name__ == "__main__":
    unittest.main()
