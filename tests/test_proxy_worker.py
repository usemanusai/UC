import unittest
from unittest.mock import patch, MagicMock
import threading
import time

from engine.core.proxy_worker import ProxySourceWorker

class DummyProxyRotator:
    loaded_proxies = []
    mode = ""

    @classmethod
    def load(cls, proxies, mode="Rotating Proxies"):
        cls.loaded_proxies = proxies
        cls.mode = mode

class TestProxySourceWorker(unittest.TestCase):
    def setUp(self):
        DummyProxyRotator.loaded_proxies = []
        DummyProxyRotator.mode = ""

    @patch('urllib.request.urlopen')
    def test_proxy_source_worker_fetch_and_update(self, mock_urlopen):
        # Mock the HTTP response
        mock_response = MagicMock()
        mock_response.read.return_value = b"http://1.2.3.4:8080\n# comment\n\nsocks5://5.6.7.8:1080\n"
        mock_response.__enter__.return_value = mock_response
        mock_urlopen.return_value = mock_response

        worker = ProxySourceWorker(
            source_url="http://fake-proxy-url.com/list.txt",
            update_interval=1,
            proxy_rotator_cls=DummyProxyRotator,
            proxy_mode="Rotating Proxies"
        )

        # Manually call _fetch_and_update for deterministic testing
        worker._fetch_and_update()

        self.assertEqual(DummyProxyRotator.loaded_proxies, ["http://1.2.3.4:8080", "socks5://5.6.7.8:1080"])
        self.assertEqual(DummyProxyRotator.mode, "Rotating Proxies")

    @patch('urllib.request.urlopen')
    def test_proxy_source_worker_thread_lifecycle(self, mock_urlopen):
        # Provide an empty response to prevent errors
        mock_response = MagicMock()
        mock_response.read.return_value = b"http://1.1.1.1:8080"
        mock_response.__enter__.return_value = mock_response
        mock_urlopen.return_value = mock_response

        worker = ProxySourceWorker(
            source_url="http://fake-proxy-url.com/list.txt",
            update_interval=1,
            proxy_rotator_cls=DummyProxyRotator,
            proxy_mode="Static Proxies"
        )

        worker.start()
        # Allow it to run its first fetch
        time.sleep(0.1)
        worker.stop()
        worker.join(timeout=2)

        self.assertFalse(worker.is_alive())
        self.assertTrue(DummyProxyRotator.loaded_proxies)

from engine.core.proxy_worker import ProxyHealthDaemon
import concurrent.futures

class TestProxyHealthDaemon(unittest.TestCase):
    def setUp(self):
        DummyProxyRotator.loaded_proxies = []
        DummyProxyRotator._proxies = []
        DummyProxyRotator.mode = ""
        DummyProxyRotator._lock = threading.Lock()
        DummyProxyRotator.successes = []
        DummyProxyRotator.failures = []

        @classmethod
        def report_success(cls, proxy):
            cls.successes.append(proxy)

        @classmethod
        def report_failure(cls, proxy):
            cls.failures.append(proxy)

        DummyProxyRotator.report_success = report_success
        DummyProxyRotator.report_failure = report_failure

    @patch('socket.socket')
    def test_proxy_health_daemon_check_proxies(self, mock_socket_class):
        DummyProxyRotator._proxies = [
            "http://1.2.3.4:8080",
            "socks5://user:pass@5.6.7.8:1080",
            "9.10.11.12:8080:user:pass",
            "invalid_format"
        ]

        # Mock socket.connect_ex behavior
        mock_socket = MagicMock()
        mock_socket_class.return_value.__enter__.return_value = mock_socket

        # Simulate successful connection for the first and third proxy, failure for the second
        def side_effect(address):
            if address[0] in ['1.2.3.4', '9.10.11.12']:
                return 0 # Success
            return 1 # Failure

        mock_socket.connect_ex.side_effect = side_effect

        daemon = ProxyHealthDaemon(
            proxy_rotator_cls=DummyProxyRotator,
            check_interval=1,
            timeout=1.0,
            max_workers=2
        )

        daemon._check_proxies()

        self.assertIn("http://1.2.3.4:8080", DummyProxyRotator.successes)
        self.assertIn("9.10.11.12:8080:user:pass", DummyProxyRotator.successes)
        self.assertIn("socks5://user:pass@5.6.7.8:1080", DummyProxyRotator.failures)
        self.assertIn("invalid_format", DummyProxyRotator.failures)
