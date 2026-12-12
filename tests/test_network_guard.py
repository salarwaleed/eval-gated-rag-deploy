import socket

import pytest

from .conftest import NetworkBlockedError


def test_outbound_connect_is_blocked():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s, pytest.raises(NetworkBlockedError):
        s.connect(("203.0.113.1", 443))  # TEST-NET-3, never routable


def test_dns_lookup_is_blocked():
    with pytest.raises(NetworkBlockedError):
        socket.getaddrinfo("example.com", 443)
