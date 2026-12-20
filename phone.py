"""Viewing the dashboard from a phone on the same Wi-Fi (added in 2.0).

The installer's "view on my phone" checkbox sets HKLM\\SOFTWARE\\PC Monitor\\PhoneAccess
(1 or 0) and adds a Windows Firewall rule that lets devices on the local network reach
PC Monitor's pythonw.exe. When it's on, app.py serves the page on all network
interfaces instead of only on this PC, and the dashboard's Phone button shows the
address as a QR code to scan with the phone's camera.
"""
import ipaddress
import socket

import psutil

REG_KEY = r"SOFTWARE\PC Monitor"
REG_VALUE = "PhoneAccess"


def enabled():
    """The installer's choice. Missing value (no installer, e.g. testing): off."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, REG_KEY) as k:
            return bool(winreg.QueryValueEx(k, REG_VALUE)[0])
    except (ImportError, OSError):
        return False


def _usable(ip):
    try:
        a = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    return a.is_private and not a.is_loopback and not a.is_link_local


def lan_addresses():
    """This PC's home-network IPv4 addresses, the one with the default route first."""
    found = []
    try:   # no packet is sent: connect() on UDP only picks the outgoing interface
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
            if _usable(ip):
                found.append(ip)
    except OSError:
        pass
    try:
        stats = psutil.net_if_stats()
        for name, addrs in psutil.net_if_addrs().items():
            if name in stats and not stats[name].isup:
                continue
            for a in addrs:
                if a.family == socket.AF_INET and _usable(a.address) and a.address not in found:
                    found.append(a.address)
    except (OSError, psutil.Error):
        pass
    return found


def qr_svg(text):
    """QR code as an inline SVG: black on white with the standard quiet zone, so
    phone cameras read it in any dashboard theme."""
    import segno
    return segno.make(text, error="m").svg_inline(border=4, dark="#000", light="#fff", omitsize=True)   # viewBox only: CSS sizes it


def info(bound_host, port):
    """What the Phone button shows. bound_host is the address the server listens on."""
    if bound_host in ("127.0.0.1", "localhost"):
        return {"enabled": False, "reason": "off"}
    addrs = lan_addresses()
    if not addrs:
        return {"enabled": True, "reason": "no-network", "urls": []}
    urls = [f"http://{ip}:{port}/" for ip in addrs]
    return {"enabled": True, "reason": "", "urls": urls, "qr": qr_svg(urls[0])}
