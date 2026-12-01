import unittest

from pcremote.network import Tailscale
from tests.fakewin import FakeWin


class NetworkTest(unittest.TestCase):
    def test_tailscale_is_the_tunnel_only(self):
        net = Tailscale(FakeWin())
        self.assertEqual((net.mode, net.port, net.address()), ("vpn", 4970, ("100.64.0.1", "Running")))
        self.assertTrue(net.allows("100.101.102.103"))
        for ip in ("192.168.1.77", "10.0.0.5", "8.8.8.8"):
            self.assertFalse(net.allows(ip), ip)


if __name__ == "__main__":
    unittest.main()
