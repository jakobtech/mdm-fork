"""Bind every connection to one network adapter.

The app can be pinned to a single interface (a VPN adapter, for example). When
an adapter is configured, every connection is made from its address: the HTTP
downloads, the size probes, the form resolver and the solver's browser (which
is pointed at a small local tunnel that binds the connections for it).

If the adapter is missing – the VPN dropped, the cable was pulled – the bind
fails and an :class:`AdapterError` is raised *before* a single byte is sent.
Nothing silently falls back to the default route, so the real IP address
cannot leak.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import sys
import threading
import urllib.parse
import urllib.request


class AdapterError(RuntimeError):
    """The configured adapter cannot be used, so nothing may be sent."""


_lock = threading.RLock()
_adapter = ""
_address = ""
_tunnel: "_Tunnel | None" = None


# -- Interface discovery ----------------------------------------------------
def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value.strip("[]"))
        return True
    except ValueError:
        return False


def _bind_test(address: str) -> bool:
    """True when a socket can be bound to this address (so it is local)."""
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            sock.bind((address, 0))
        return True
    except OSError:
        return False


def _linux_address(name: str) -> str:
    """IPv4 address of a Linux interface (SIOCGIFADDR, no extra packages)."""
    import fcntl
    import struct

    request = struct.pack("256s", name.encode("utf-8", "replace")[:15])
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        answer = fcntl.ioctl(sock.fileno(), 0x8915, request)  # SIOCGIFADDR
    return socket.inet_ntoa(answer[20:24])


def _windows_adapters() -> dict[str, list[str]]:
    """Friendly name -> local addresses, via GetAdaptersAddresses."""
    import ctypes
    from ctypes import wintypes

    class _SocketAddress(ctypes.Structure):
        _fields_ = [("lpSockaddr", ctypes.c_void_p), ("iSockaddrLength", ctypes.c_int)]

    class _Unicast(ctypes.Structure):
        pass

    _Unicast._fields_ = [
        ("Length", wintypes.ULONG),
        ("Flags", wintypes.DWORD),
        ("Next", ctypes.POINTER(_Unicast)),
        ("Address", _SocketAddress),
    ]

    class _Adapter(ctypes.Structure):
        pass

    _Adapter._fields_ = [
        ("Length", wintypes.ULONG),
        ("IfIndex", wintypes.DWORD),
        ("Next", ctypes.POINTER(_Adapter)),
        ("AdapterName", ctypes.c_char_p),
        ("FirstUnicastAddress", ctypes.POINTER(_Unicast)),
        ("FirstAnycastAddress", ctypes.c_void_p),
        ("FirstMulticastAddress", ctypes.c_void_p),
        ("FirstDnsServerAddress", ctypes.c_void_p),
        ("DnsSuffix", ctypes.c_wchar_p),
        ("Description", ctypes.c_wchar_p),
        ("FriendlyName", ctypes.c_wchar_p),
    ]

    iphlpapi = ctypes.WinDLL("iphlpapi.dll")
    flags = 0x2 | 0x4 | 0x8  # skip anycast, multicast and DNS servers
    size = wintypes.ULONG(16 * 1024)
    for _ in range(3):
        buffer = ctypes.create_string_buffer(size.value)
        result = iphlpapi.GetAdaptersAddresses(
            0, flags, None, buffer, ctypes.byref(size))  # 0 = AF_UNSPEC
        if result == 0:
            break
        if result != 111:  # ERROR_BUFFER_OVERFLOW, otherwise give up
            return {}
    else:
        return {}

    found: dict[str, list[str]] = {}
    node = ctypes.cast(buffer, ctypes.POINTER(_Adapter))
    while node:
        entry = node.contents
        name = entry.FriendlyName or ""
        addresses = found.setdefault(name, [])
        unicast = entry.FirstUnicastAddress
        while unicast:
            item = unicast.contents
            raw = item.Address.lpSockaddr
            length = item.Address.iSockaddrLength
            if raw and length >= 8:
                family = int.from_bytes(ctypes.string_at(raw, 2), sys.byteorder)
                if family == socket.AF_INET:
                    addresses.append(socket.inet_ntop(socket.AF_INET, ctypes.string_at(raw + 4, 4)))
                elif family == socket.AF_INET6:
                    addresses.append(socket.inet_ntop(socket.AF_INET6, ctypes.string_at(raw + 8, 16)))
            unicast = item.Next
        node = entry.Next
    return found


def _adapter_table() -> dict[str, list[str]]:
    """Interface name -> addresses, best effort per platform."""
    if sys.platform == "win32":
        try:
            return _windows_adapters()
        except Exception:
            return {}
    table: dict[str, list[str]] = {}
    try:
        names = [name for _, name in socket.if_nameindex()]
    except OSError:
        return table
    for name in names:
        if sys.platform.startswith("linux"):
            try:
                table[name] = [_linux_address(name)]
                continue
            except OSError:
                pass
        table[name] = []
    return table


def adapters() -> list[tuple[str, str]]:
    """``(name, address)`` for every interface; address may be empty."""
    return sorted((name, (values[0] if values else ""))
                  for name, values in _adapter_table().items())


# -- Binding ----------------------------------------------------------------
def resolve(adapter: str) -> str:
    """Local address of ``adapter`` (name or literal IP); raises if unusable."""
    adapter = (adapter or "").strip()
    if not adapter:
        return ""
    if _is_ip(adapter):
        address = adapter.strip("[]")
        if _bind_test(address):
            return address
        raise AdapterError(
            f"The address {address} is not on this machine – nothing is sent.")
    for name, addresses in _adapter_table().items():
        if name.lower() != adapter.lower():
            continue
        for address in addresses:
            if _bind_test(address):
                return address
        break
    names = ", ".join(name for name, _ in adapters()) or "none found"
    raise AdapterError(
        f"Network adapter “{adapter}” is not available (adapters: {names}) – "
        "nothing is sent to avoid an IP leak.")


def _connection(base, address: str):
    class Bound(base):  # type: ignore[misc, valid-type]
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("source_address", (address, 0))
            super().__init__(*args, **kwargs)

    return Bound


class _BoundHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, address: str):
        super().__init__()
        self._address = address

    def http_open(self, req):
        return self.do_open(_connection(http.client.HTTPConnection, self._address), req)


class _BoundHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, address: str):
        super().__init__()
        self._address = address

    def https_open(self, req):
        return self.do_open(_connection(http.client.HTTPSConnection, self._address),
                            req, context=self._context)


def build_opener(*handlers) -> urllib.request.OpenerDirector:
    """Opener whose connections leave through the bound adapter."""
    if not _address:
        return urllib.request.build_opener(*handlers)
    return urllib.request.build_opener(
        _BoundHTTPHandler(_address), _BoundHTTPSHandler(_address), *handlers)


def configure(adapter: str) -> str:
    """Bind the process to ``adapter``; empty string disables the binding.

    Raises :class:`AdapterError` when the adapter is not usable right now.
    """
    global _adapter, _address
    adapter = (adapter or "").strip()
    address = resolve(adapter)
    with _lock:
        changed = adapter != _adapter or address != _address
        _adapter, _address = adapter, address
    if changed:
        shutdown()
    urllib.request.install_opener(build_opener())
    return address


def current() -> tuple[str, str]:
    """``(adapter, address)`` as configured; empty strings when unbound."""
    with _lock:
        return _adapter, _address


def curl_interface() -> str | None:
    """Value for curl's interface option: the local IP, or None."""
    return _address or None


# -- Tunnel for the solver's browser ---------------------------------------
def _copy(src: socket.socket, dst: socket.socket) -> None:
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def _deny(client: socket.socket, status: str, text: str) -> None:
    body = text.encode("utf-8", "replace")
    head = (f"HTTP/1.1 {status}\r\nContent-Type: text/plain; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n")
    try:
        client.sendall(head.encode("latin-1") + body)
    except OSError:
        pass


class _Tunnel:
    """Minimal HTTP proxy on 127.0.0.1 that binds its sockets to the adapter."""

    def __init__(self, adapter: str):
        self.adapter = adapter
        self.url = ""
        self._server: socket.socket | None = None

    def start(self) -> str:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(16)
        self._server = server
        self.url = f"http://127.0.0.1:{server.getsockname()[1]}"
        threading.Thread(target=self._accept, name="vireo-tunnel", daemon=True).start()
        return self.url

    def stop(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            try:
                server.close()
            except OSError:
                pass

    def _accept(self) -> None:
        while self._server is not None:
            try:
                client, _ = self._server.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(client,), daemon=True).start()

    # -- One proxied connection ------------------------------------------
    def _handle(self, client: socket.socket) -> None:
        upstream = None
        try:
            client.settimeout(30)
            data = b""
            while b"\r\n\r\n" not in data and len(data) < 65536:
                chunk = client.recv(8192)
                if not chunk:
                    return
                data += chunk
            head, _, rest = data.partition(b"\r\n\r\n")
            lines = head.split(b"\r\n")
            try:
                method, target, version = lines[0].decode("latin-1").split(" ", 2)
            except ValueError:
                _deny(client, "400 Bad Request", "Bad request")
                return
            try:
                address = resolve(self.adapter)
            except AdapterError as e:
                _deny(client, "502 Bad Gateway", str(e))
                return

            if method.upper() == "CONNECT":
                host, _, port = target.rpartition(":")
                upstream = socket.create_connection(
                    (host.strip("[]") or target, int(port or 443)), timeout=30,
                    source_address=(address, 0))
                client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                if rest:
                    upstream.sendall(rest)
                self._bridge(client, upstream)
                return

            parsed = urllib.parse.urlsplit(target)
            if not parsed.hostname:
                _deny(client, "400 Bad Request", "Not a proxy request")
                return
            upstream = socket.create_connection(
                (parsed.hostname, parsed.port or 80), timeout=30,
                source_address=(address, 0))
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            forwarded = [f"{method} {path} {version}".encode("latin-1")]
            for line in lines[1:]:
                if line.lower().startswith(b"proxy-connection:"):
                    continue
                forwarded.append(line)
            forwarded.append(b"Connection: close")
            upstream.sendall(b"\r\n".join(forwarded) + b"\r\n\r\n" + rest)
            _copy(upstream, client)
        except OSError:
            pass
        finally:
            for sock in (client, upstream):
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass

    @staticmethod
    def _bridge(client: socket.socket, upstream: socket.socket) -> None:
        thread = threading.Thread(target=_copy, args=(upstream, client), daemon=True)
        thread.start()
        _copy(client, upstream)
        thread.join(timeout=30)


def proxy_url() -> str | None:
    """Proxy URL that routes the browser through the adapter, or None."""
    global _tunnel
    adapter, address = current()
    if not adapter:
        return None
    resolve(adapter)  # fail closed if the adapter is gone
    with _lock:
        if _tunnel is None or _tunnel.adapter != adapter:
            if _tunnel is not None:
                _tunnel.stop()
            _tunnel = _Tunnel(adapter)
            _tunnel.start()
        return _tunnel.url


def shutdown() -> None:
    """Close the tunnel (called when the app quits or the adapter changes)."""
    global _tunnel
    with _lock:
        tunnel, _tunnel = _tunnel, None
    if tunnel is not None:
        tunnel.stop()
