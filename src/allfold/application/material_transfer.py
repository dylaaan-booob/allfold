"""Anonymous bounded public GET for a caller-selected Supplement URL."""
import http.client
import ipaddress
import socket
import ssl
from threading import Lock
import time
from urllib.parse import quote, urljoin, urlsplit

from allfold.config import DEFAULT_WORKFLOW
from allfold.url_safety import normalize_public_http_url


class MaterialTransferError(Exception):
    """A finite public diagnostic without request URLs or response contents."""


def material_url(value):
    if not isinstance(value, str) or len(value) > 8192 or not normalize_public_http_url(value):
        raise ValueError('Supplement requires a public HTTP(S) URL')
    parsed = urlsplit(value)
    if parsed.port == 0:
        raise ValueError('Invalid Supplement URL port')
    return parsed._replace(fragment='').geturl()


def _public_ip(value):
    address = ipaddress.ip_address(value)
    return (address.is_global and not address.is_multicast and not address.is_reserved
            and not (isinstance(address, ipaddress.IPv6Address)
                     and (address.ipv4_mapped is not None or address.sixtofour is not None
                          or address.teredo is not None)))


class _PublicConnection(http.client.HTTPConnection):
    """Keep Host and TLS SNI on the URL's host while dialing a verified address."""

    def __init__(self, parsed, addresses, transfer, timeout):
        self.secure = parsed.scheme == 'https'
        self.default_port = 443 if self.secure else 80
        host = parsed.hostname.encode('idna').decode('ascii').rstrip('.')
        super().__init__(host, parsed.port or self.default_port, timeout=timeout)
        self.addresses = addresses
        self.transfer = transfer

    def connect(self):
        for family, kind, protocol, _, endpoint in self.addresses:
            peer = socket.socket(family, kind, protocol)
            try:
                peer.settimeout(self.timeout)
                self.transfer.observe_socket(peer)
                peer.connect(endpoint)
                if self.secure:
                    peer = ssl.create_default_context().wrap_socket(peer, server_hostname=self.host,
                        do_handshake_on_connect=False)
                    self.transfer.observe_socket(peer)
                    peer.do_handshake()
            except (OSError, ValueError) as error:
                peer.close()
                if self.transfer.interrupted or isinstance(error, ssl.SSLError):
                    raise
            else:
                self.sock = peer
                return
        raise OSError('Supplement connection failed')


class PublicMaterialTransfer:
    def __init__(self, *, resolver=socket.getaddrinfo, workflow=DEFAULT_WORKFLOW):
        self._request_seconds = workflow.supplement_request_seconds
        self._redirects = workflow.supplement_redirects
        self._resolver = resolver
        self._gate = Lock()
        self._socket = None
        self.interrupted = False

    def observe_socket(self, peer):
        with self._gate:
            if self.interrupted:
                peer.close()
                raise OSError('Supplement transfer stopped')
            self._socket = peer

    def interrupt(self):
        with self._gate:
            self.interrupted = True
            if self._socket is not None:
                try:
                    self._socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def receive(self, url, stream, *, guard, progress, deadline):
        seen = set()
        for _ in range(self._redirects + 1):
            guard()
            try:
                current = material_url(url)
                parsed = urlsplit(current)
            except ValueError:
                raise MaterialTransferError('unsafe-target') from None
            if current in seen:
                raise MaterialTransferError('redirect-loop')
            seen.add(current)
            host = parsed.hostname.encode('idna').decode('ascii').rstrip('.')
            port = parsed.port or (443 if parsed.scheme == 'https' else 80)
            try:
                addresses = tuple(self._resolver(host, port, type=socket.SOCK_STREAM))
            except OSError:
                raise MaterialTransferError('dns-failed') from None
            guard()
            if not addresses or any(not _public_ip(item[4][0]) for item in addresses):
                raise MaterialTransferError('unsafe-target')
            connection = _PublicConnection(parsed, addresses, self, min(self._request_seconds, max(0.01, deadline - time.monotonic())))
            target = quote(parsed.path or '/', safe="/%:@!$&'()*+,;=-._~")
            if parsed.query:
                target += '?' + quote(parsed.query, safe="/?%:@!$&'()*+,;=-._~")
            try:
                connection.request('GET', target, headers={'Accept-Encoding': 'identity', 'Connection': 'close'})
                with connection.getresponse() as response:
                    guard()
                    if response.status in {301, 302, 303, 307, 308}:
                        location = response.getheader('Location')
                        if not location:
                            raise MaterialTransferError('redirect-location')
                        url = urljoin(current, location)
                        if parsed.scheme == 'https' and urlsplit(url).scheme != 'https':
                            raise MaterialTransferError('redirect-scope')
                        continue
                    if (response.status != 200 or response.getheader('Content-Encoding', 'identity').lower() != 'identity'
                            or response.getheader('Transfer-Encoding', '').lower() not in {'', 'chunked'}):
                        raise MaterialTransferError('supplement-response')
                    self._copy(response, stream, guard, progress)
                    return current
            except (OSError, http.client.HTTPException, ValueError):
                guard()
                raise MaterialTransferError('supplement-transport') from None
            finally:
                connection.close()
                with self._gate:
                    self._socket = None
        raise MaterialTransferError('redirect-limit')

    @staticmethod
    def _copy(response, stream, guard, progress):
        total = response.length
        received = 0
        while True:
            guard()
            chunk = response.read1(256 * 1024)
            if not chunk:
                break
            stream.write(chunk)
            received += len(chunk)
            progress(dict(received_bytes=received, total_bytes=total))
        guard()
        if not received or total is not None and received != total:
            raise MaterialTransferError('incomplete-response')
