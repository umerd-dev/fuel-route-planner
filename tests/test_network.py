import socket

import pytest
from django.conf import settings
from pytest_socket import SocketConnectBlockedError


@pytest.mark.filterwarnings("ignore:A test tried to use socket")
def test_tests_cannot_reach_the_internet():
    # A literal address, so the test needs no DNS (offline machines, CI).
    with pytest.raises(SocketConnectBlockedError):
        socket.create_connection(("1.1.1.1", 443), timeout=2)


def test_tests_can_still_reach_the_database_host():
    # psycopg connects from C (libpq), which pytest-socket cannot see, so
    # check the allow list with a Python socket to the same host and port.
    database = settings.DATABASES["default"]
    with socket.create_connection((database["HOST"], int(database["PORT"] or 5432)), timeout=5):
        pass
