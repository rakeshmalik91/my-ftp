"""This machine's own addresses: what other devices can open, and whether a
port is already taken.
"""
import socket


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
    return addrs


def port_in_use(host, port):
    """True if something on this machine is already listening on the port.

    Needed because on Windows SO_REUSEADDR lets a second server bind the same
    port and silently take over incoming connections.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0
