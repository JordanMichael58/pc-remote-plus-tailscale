import tempfile
import unittest
from pathlib import Path

from pcremote.auth import Pairing, host_ok, is_local, is_vpn, origin_ok


def allowed(ip):  # the server's gate in the Tailscale version: this PC or the tunnel
    return is_local(ip) or is_vpn(ip)


class GateTest(unittest.TestCase):
    def test_only_this_pc_and_the_vpn_get_in(self):  # no LAN (not even a router's OpenVPN range), no WAN
        for ip, want in [("127.0.0.1", True), ("::1", True), ("100.64.0.1", True), ("100.101.102.103", True),
                         ("100.127.255.254", True), ("::ffff:100.100.1.2", True), ("fd7a:115c:a1e0::1", True),
                         ("192.168.2.20", False), ("10.0.0.5", False), ("10.8.0.5", False), ("172.20.1.1", False),
                         ("::ffff:192.168.2.5", False), ("100.63.255.255", False), ("100.128.0.1", False),
                         ("8.8.8.8", False), ("fe80::1", False), ("garbage", False), ("", False)]:
            self.assertEqual(allowed(ip), want, ip)
        self.assertTrue(is_vpn("100.100.100.100"))
        self.assertFalse(is_vpn("127.0.0.1"))

    def test_origin_ok(self):
        h = "100.101.102.103:4970"
        self.assertTrue(origin_ok("http://" + h, h))
        for bad in ("http://evil.com", None, "https://" + h):
            self.assertFalse(origin_ok(bad, h))
        self.assertFalse(origin_ok("http://", ""))

    def test_host_ok_only_ip_or_localhost(self):  # a DNS-rebinding site sends its own name as Host
        for h in ("127.0.0.1:4970", "100.101.102.103:4970", "localhost:4970", "[::1]:4970", "127.0.0.1"):
            self.assertTrue(host_ok(h), h)
        for h in ("evil.com:4970", "127.0.0.1.nip.io:4970", "", None, "[::1", "localhost.evil.com"):
            self.assertFalse(host_ok(h), h)


class PairingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "paired.json"
        self.t = [0.0]

    def tearDown(self):
        self.tmp.cleanup()

    def new(self):
        return Pairing(self.path, clock=lambda: self.t[0])

    def test_ticket_gives_a_token_once(self):
        p = self.new()
        ticket = p.new_ticket()
        self.assertRegex(ticket, r"^[A-Za-z0-9_-]{43}$")  # 32 random bytes
        tok = p.pair(ticket)
        self.assertTrue(p.valid(tok))
        self.assertFalse(p.valid("x"))
        self.assertFalse(p.valid(None))
        self.assertIsNone(p.pair(ticket))  # single use
        self.assertEqual((p.pairings, p.phones), (1, 1))

    def test_ticket_lives_120_seconds(self):
        p = self.new()
        ticket = p.new_ticket()
        self.t[0] = 119.9
        self.assertIsNotNone(p.pair(ticket))
        late = p.new_ticket()
        self.t[0] += 120
        self.assertIsNone(p.pair(late))

    def test_wrong_ticket_burns_nothing_and_pairing_spends_all(self):
        p = self.new()
        old = p.new_ticket()
        self.t[0] = 10
        new = p.new_ticket()  # the dashboard refreshed its QR code
        for bad in ("", "x", None, 1234, old + "x", "å" * 43, {"t": old}):
            self.assertIsNone(p.pair(bad), bad)
        self.assertIsNotNone(p.pair(old))  # scanned just before the refresh: still fine
        self.assertIsNone(p.pair(new))  # a photo of the newer QR code is worthless now

    def test_tokens_persist_hashed_and_eight_are_kept(self):
        p = self.new()
        tokens = [p.pair(p.new_ticket()) for _ in range(9)]
        again = self.new()
        self.assertFalse(again.valid(tokens[0]))
        self.assertTrue(all(again.valid(t) for t in tokens[1:]))
        self.assertNotIn(tokens[-1], self.path.read_text(encoding="utf-8"))

    def test_forget_all_locks_every_phone_out(self):
        p = self.new()
        tok = p.pair(p.new_ticket())
        shown = p.new_ticket()
        p.forget_all()
        self.assertFalse(p.valid(tok))
        self.assertIsNone(p.pair(shown))  # a QR code still on screen is dead too
        self.assertEqual(self.new().phones, 0)


if __name__ == "__main__":
    unittest.main()
