"""Which network the phones may come from: this PC's address on it right now (the phone listener binds there and the
QR code points there), and whether a request's source address belongs to it."""
from .auth import is_vpn


class Tailscale:
    """Phones only through Tailscale (100.64.0.0/10): from anywhere, never from the LAN or the internet."""
    mode, port = "vpn", 4970
    max_age = None  # paired until forgotten (Tailscale already authenticates the device)

    def __init__(self, win):
        self.win = win

    def address(self) -> tuple[str | None, str | None]:
        return self.win.tailscale()  # (IP while `tailscale status` says Running, BackendState)

    @staticmethod
    def allows(ip: str) -> bool:
        return is_vpn(ip)
