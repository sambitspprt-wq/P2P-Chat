"""Small, dependency-free helpers: validation, local IP discovery, error translation."""

from __future__ import annotations

import errno
import ipaddress
import socket
from datetime import datetime

# Windows Sockets error codes (WSAE*) that have no errno equivalent on Windows
_WSA_ACCESS = 10013          # permission denied (port reserved / blocked)
_WSA_ADDR_IN_USE = 10048
_WSA_ADDR_NOT_AVAIL = 10049
_WSA_NET_DOWN = 10050
_WSA_NET_UNREACH = 10051
_WSA_CONN_ABORTED = 10053
_WSA_CONN_RESET = 10054
_WSA_TIMED_OUT = 10060
_WSA_CONN_REFUSED = 10061
_WSA_HOST_UNREACH = 10065


class ValidationError(ValueError):
    """Raised when user input (IP, port, nickname, message) is invalid."""


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def validate_ip(value: str, *, allow_any: bool = False) -> str:
    """Validate an IPv4 address string. Returns the normalized address.

    allow_any=True permits 0.0.0.0 (meaningful only for binding a server).
    Hostnames are deliberately rejected: the app connects by IP address.
    """
    value = (value or "").strip()
    if not value:
        raise ValidationError("Please enter an IP address.")
    if value.lower() == "localhost":
        return "127.0.0.1"
    try:
        addr = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError:
        raise ValidationError(
            f"'{value}' is not a valid IPv4 address (expected four numbers 0-255, e.g. 192.168.1.20)."
        ) from None
    if addr.is_unspecified and not allow_any:
        raise ValidationError("0.0.0.0 cannot be used as a remote address.")
    if addr.is_multicast or (addr == ipaddress.IPv4Address("255.255.255.255")):
        raise ValidationError(f"{value} is a multicast/broadcast address and cannot be used.")
    return str(addr)


def validate_port(value: str | int) -> int:
    """Validate a TCP port (1-65535). Returns it as an int."""
    text = str(value).strip()
    if not text:
        raise ValidationError("Please enter a port number.")
    if not text.isdigit():
        raise ValidationError(f"'{text}' is not a valid port. Use a whole number between 1 and 65535.")
    port = int(text)
    if not 1 <= port <= 65535:
        raise ValidationError(f"Port {port} is out of range. Use a number between 1 and 65535.")
    return port


# --------------------------------------------------------------------------- #
# Local network information
# --------------------------------------------------------------------------- #
def get_primary_local_ip() -> str:
    """Return the IPv4 address of the interface used for outbound traffic.

    Uses the 'UDP connect' trick: connecting a UDP socket sends no packets but
    makes the OS pick a route, revealing the LAN address. Falls back to 127.0.0.1.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("0."):
            return ip
    except OSError:
        pass
    finally:
        sock.close()
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip:
            return ip
    except OSError:
        pass
    return "127.0.0.1"


def get_local_ipv4_addresses() -> list[str]:
    """All IPv4 addresses of this machine (primary first, loopback last)."""
    found: list[str] = []

    try:  # psutil gives the most complete list (optional dependency)
        import psutil

        for addrs in psutil.net_if_addrs().values():
            for a in addrs:
                if a.family == socket.AF_INET and a.address:
                    found.append(a.address)
    except Exception:  # psutil missing or failing -> fall back to stdlib
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                found.append(info[4][0])
        except OSError:
            pass

    primary = get_primary_local_ip()
    unique: list[str] = []
    for ip in [primary, *found]:
        if ip not in unique and not ip.startswith("127."):
            unique.append(ip)
    # Link-local (169.254.x.x / APIPA) addresses usually mean "no DHCP"; list them
    # after normal LAN addresses, but keep them if they are all we have.
    normal = [ip for ip in unique if not ip.startswith("169.254.")]
    link_local = [ip for ip in unique if ip.startswith("169.254.")]
    return normal + link_local + ["127.0.0.1"]


def get_best_local_ip() -> str:
    """The address a peer on the LAN should use to reach this computer."""
    return get_local_ipv4_addresses()[0]


# --------------------------------------------------------------------------- #
# Error translation
# --------------------------------------------------------------------------- #
def friendly_socket_error(exc: BaseException, *, host: str = "", port: int | None = None) -> str:
    """Translate a socket exception into a sentence a user can act on."""
    target = f"{host}:{port}" if host and port else (host or "the peer")
    code = getattr(exc, "winerror", None) or getattr(exc, "errno", None)

    if isinstance(exc, ConnectionRefusedError) or code in (errno.ECONNREFUSED, _WSA_CONN_REFUSED):
        return (f"Connection refused by {target}. Make sure the other peer has clicked "
                f"'Start Listening' on that port and that its firewall allows the app.")
    if isinstance(exc, (socket.timeout, TimeoutError)) or code in (errno.ETIMEDOUT, _WSA_TIMED_OUT):
        return (f"Timed out connecting to {target}. Check the IP address, that both computers "
                f"are on the same network, and the firewall settings on the listening PC.")
    if code in (errno.EADDRINUSE, _WSA_ADDR_IN_USE):
        return (f"Port {port} is already in use (another instance of this app or another program "
                f"is listening on it). Choose a different port.")
    if code in (errno.EADDRNOTAVAIL, _WSA_ADDR_NOT_AVAIL):
        return f"The address {target} is not available on this computer."
    if code in (errno.EACCES, _WSA_ACCESS):
        return (f"Permission denied for port {port}. The port may be reserved by Windows or blocked; "
                f"try a port between 1025 and 49151 (e.g. 5050).")
    if code in (errno.ENETUNREACH, _WSA_NET_UNREACH, _WSA_NET_DOWN, errno.ENETDOWN):
        return "The network is unreachable. Check that this computer is connected to a network."
    if code in (errno.EHOSTUNREACH, _WSA_HOST_UNREACH):
        return f"Host {target} is unreachable. Check the IP address and that the peer is online."
    if isinstance(exc, (ConnectionResetError, ConnectionAbortedError)) or code in (
        errno.ECONNRESET, errno.ECONNABORTED, _WSA_CONN_RESET, _WSA_CONN_ABORTED
    ):
        return "The connection was closed unexpectedly by the peer."
    if isinstance(exc, socket.gaierror):
        return f"Could not resolve address {target}."
    return f"Network error: {exc}"


def is_addr_in_use(exc: BaseException) -> bool:
    code = getattr(exc, "winerror", None) or getattr(exc, "errno", None)
    return code in (errno.EADDRINUSE, _WSA_ADDR_IN_USE)


def format_time(ts: float, with_date: bool = False) -> str:
    fmt = "%Y-%m-%d %H:%M:%S" if with_date else "%H:%M"
    return datetime.fromtimestamp(ts).strftime(fmt)


def format_bytes(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"


def format_duration(seconds: float) -> str:
    seconds = int(max(0, seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
