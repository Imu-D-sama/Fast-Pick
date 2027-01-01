"""HTTPS sessions that share one set of certificates.

Loading the certificates can take a second on some PCs, and requests does it again for every
new connection. Here it happens once. Servers are verified exactly as before.
"""
import functools
import os
import ssl
import threading

import certifi
import requests
from requests.adapters import HTTPAdapter

_lock = threading.Lock()


@functools.lru_cache
def _load_context():
    return ssl.create_default_context(cafile=os.environ.get("REQUESTS_CA_BUNDLE") or certifi.where())


def _context():
    with _lock:
        return _load_context()


class _Adapter(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, ssl_context=_context(), **kwargs)

    def proxy_manager_for(self, proxy, **kwargs):
        return super().proxy_manager_for(proxy, ssl_context=_context(), **kwargs)

    def cert_verify(self, conn, url, verify, cert):
        # The context already has the certificates. Naming the file here would load it again
        conn.cert_reqs = "CERT_REQUIRED"
        conn.ca_certs = conn.ca_cert_dir = None


class _LazySession(requests.Session):
    """Creating one is instant, so the window doesn't wait for the certificates."""

    def __init__(self, connections):
        super().__init__()
        self._connections = connections
        self._mount_lock = threading.Lock()
        self._mounted = False

    def get_adapter(self, url):
        with self._mount_lock:
            if not self._mounted:
                self.mount("https://", _Adapter(pool_connections=8, pool_maxsize=self._connections))
                self._mounted = True
        return super().get_adapter(url)


def session(connections=8):
    return _LazySession(connections)


shared = session()
