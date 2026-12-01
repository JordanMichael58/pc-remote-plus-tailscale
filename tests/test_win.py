"""The real Windows layer, read-only: it captures the screen and reads stats, but never sends a key or moves the mouse."""
import ipaddress
import struct
import subprocess
import sys
import unittest
from unittest import mock

from pcremote.auth import TAILNET


def jpeg_size(data: bytes) -> tuple[int, int]:
    i = data.find(b"\xff\xc0")  # baseline frame header: height, width
    h, w = struct.unpack(">HH", data[i + 5:i + 9])
    return w, h


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WinTest(unittest.TestCase):
    def setUp(self):
        from pcremote.win import Win
        self.win = Win()

    def test_monitors_put_the_primary_first(self):
        mons = self.win.monitors()
        self.assertTrue(mons)
        self.assertTrue(mons[0]["primary"])
        self.assertTrue(all(m["w"] > 0 and m["h"] > 0 for m in mons))

    def test_grab_is_a_scaled_jpeg(self):
        mon = self.win.monitors()[0]
        data = self.win.grab(0, max_w=640, quality=50)
        self.assertEqual((data[:2], data[-2:]), (b"\xff\xd8", b"\xff\xd9"))  # a whole JPEG, nothing after the end
        w, h = jpeg_size(data)
        self.assertEqual(w, min(640, mon["w"]))
        self.assertAlmostEqual(h / w, mon["h"] / mon["w"], delta=0.01)

    def test_stats_are_percentages(self):
        s = self.win.stats()
        self.assertTrue(0 <= s["cpu"] <= 100 and 0 <= s["ram"] <= 100 and s["ram_total_gb"] > 0)

    def test_vpn_ip_needs_the_tunnel_route_and_a_running_tailscale(self):
        tun = "100.101.102.103"
        for route, state, want in [(tun, None, tun),           # no tailscale CLI: the route decides alone
                                   (tun, "Running", tun),
                                   (tun, "NeedsLogin", None),  # logged out: no dead QR code
                                   (tun, "Stopped", None),
                                   (tun, "", None),            # CLI failed: service stopped or timed out
                                   ("192.168.2.20", "Running", None),  # the route leaves by the LAN: tunnel down
                                   (None, None, None)]:
            with mock.patch.object(self.win, "tunnel_route_ip", return_value=route), \
                    mock.patch.object(self.win, "tailscale_state", return_value=state):
                self.assertEqual(self.win.tailscale(), (want, state), (route, state))
                self.assertEqual(self.win.vpn_ip(), want)

    def test_tailscale_state_reads_backend_state(self):
        with mock.patch("pcremote.win.shutil.which", return_value=None), \
                mock.patch.object(self.win, "installed_tailscale", return_value=None):
            self.assertIsNone(self.win.tailscale_state())
        run = mock.Mock(return_value=mock.Mock(stdout=b'{"BackendState": "NeedsLogin", "Self": {}}'))
        with mock.patch("pcremote.win.shutil.which", return_value="tailscale.exe"), \
                mock.patch("pcremote.win.subprocess.run", run):
            self.assertEqual(self.win.tailscale_state(), "NeedsLogin")
            self.assertEqual(run.call_args.args[0], ["tailscale.exe", "status", "--json"])
            for out in (b"", b"failed to connect to local tailscaled", b"[]", b"{}"):
                run.return_value = mock.Mock(stdout=out)
                self.assertEqual(self.win.tailscale_state(), "", out)
            run.side_effect = subprocess.TimeoutExpired("tailscale", 5)
            self.assertEqual(self.win.tailscale_state(), "")

    def test_vpn_ip_on_this_pc_is_none_or_a_tailnet_address(self):
        ip = self.win.vpn_ip()
        if ip is not None:
            self.assertIn(ipaddress.ip_address(ip), TAILNET)


if __name__ == "__main__":
    unittest.main()
