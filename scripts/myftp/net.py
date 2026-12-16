"""This machine's own addresses: what other devices can open, and whether a
port is already taken.
"""
import socket


def _primary_lan_ip():
    """The outward-facing local IP, via a UDP "connect" (sends no traffic).

    The kernel picks the source address it would use to reach the public
    resolver, which is the primary LAN interface on Windows, Linux and
    macOS alike. Returns "" when there is no route at all (offline).
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(0.5)
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return ""


def lan_addresses(port):
    addrs = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, port, socket.AF_INET):
            ip = info[4][0]
            if ip not in addrs and not ip.startswith("127."):
                addrs.append(ip)
    except OSError:
        pass
    # On some Linux/macOS setups the hostname resolves only to loopback;
    # the primary interface address is still reachable by other devices.
    primary = _primary_lan_ip()
    if primary and primary not in addrs and not primary.startswith("127."):
        addrs.append(primary)
    return addrs


def port_in_use(host, port):
    """True if something on this machine is already listening on the port.

    Needed because SO_REUSEADDR (notably on Windows) lets a second server
    bind the same port and silently take over incoming connections.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0
