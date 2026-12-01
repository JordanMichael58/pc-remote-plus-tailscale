import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pc_remote
from pcremote.network import Tailscale
from pcremote.server import VpnListener
from tests.fakewin import FakeWin


class MainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults(self):
        a = pc_remote.parse_args([])
        self.assertEqual((a.port, a.data, a.no_browser), (4970, pc_remote.ROOT / "data", False))

    def test_build_listens_on_this_pc_and_follows_the_vpn(self):
        srv, vpn = pc_remote.build(pc_remote.parse_args(["--port", "0", "--data", self.tmp.name]), win=FakeWin())
        try:
            self.assertEqual(srv.server_address[0], "127.0.0.1")  # never 0.0.0.0, never the LAN
            self.assertIsInstance(vpn, VpnListener)
            self.assertEqual(vpn.vpn_ip(), "100.64.0.1")
            self.assertIsInstance(srv.api.network, Tailscale)
            self.assertEqual(srv.api.pairing.path, Path(self.tmp.name) / "paired.json")
            self.assertEqual(srv.api.port, srv.server_address[1])  # the QR code carries the port really bound
            self.assertEqual(srv.api.actions_path, pc_remote.ROOT / "actions.json")
        finally:
            srv.server_close()

    def test_a_taken_port_says_so_and_opens_the_running_one(self):
        out, opened = io.StringIO(), []
        with mock.patch.object(pc_remote, "build", side_effect=OSError("in use")), \
                mock.patch.object(pc_remote.webbrowser, "open", opened.append), contextlib.redirect_stdout(out):
            self.assertEqual(pc_remote.main(["--port", "4971", "--data", self.tmp.name]), 1)
        self.assertIn("running already", out.getvalue())
        self.assertEqual(opened, ["http://127.0.0.1:4971/"])


if __name__ == "__main__":
    unittest.main()
