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

class TestProxyHealthDaemon(unittest.TestCase):
    def setUp(self):
        DummyProxyRotator.loaded_proxies = ["http://1.1.1.1:8080", "2.2.2.2:9090"]
        DummyProxyRotator.mode = "Static Proxies"
        DummyProxyRotator.failures = []
        DummyProxyRotator.successes = []

        # Monkeypatch DummyProxyRotator to collect successes/failures
        def report_success(proxy):
            DummyProxyRotator.successes.append(proxy)
        def report_failure(proxy):
            DummyProxyRotator.failures.append(proxy)
        def is_loaded():
            return len(DummyProxyRotator.loaded_proxies) > 0

        DummyProxyRotator.report_success = report_success
        DummyProxyRotator.report_failure = report_failure
        DummyProxyRotator.is_loaded = is_loaded
        DummyProxyRotator._proxies = DummyProxyRotator.loaded_proxies
        DummyProxyRotator._lock = threading.Lock()

    @patch('socket.socket')
    def test_proxy_health_daemon_checks(self, mock_socket_cls):
        from engine.core.proxy_worker import ProxyHealthDaemon

        # Setup mock socket
        mock_socket_instance = MagicMock()

        # Make the first proxy succeed (return 0) and the second fail (return 111)
        def side_effect(address):
            if address[0] == "1.1.1.1":
                return 0
            return 111

        mock_socket_instance.connect_ex.side_effect = side_effect
        mock_socket_instance.__enter__.return_value = mock_socket_instance
        mock_socket_cls.return_value = mock_socket_instance

        daemon = ProxyHealthDaemon(proxy_rotator_cls=DummyProxyRotator, check_interval=1, timeout=0.1)

        # Test manually without starting the thread
        daemon._check_all_proxies()

        self.assertIn("http://1.1.1.1:8080", DummyProxyRotator.successes)
        self.assertIn("2.2.2.2:9090", DummyProxyRotator.failures)

    @patch('socket.socket')
    def test_proxy_health_daemon_lifecycle(self, mock_socket_cls):
        from engine.core.proxy_worker import ProxyHealthDaemon

        mock_socket_instance = MagicMock()
        mock_socket_instance.connect_ex.return_value = 0
        mock_socket_instance.__enter__.return_value = mock_socket_instance
        mock_socket_cls.return_value = mock_socket_instance

        daemon = ProxyHealthDaemon(proxy_rotator_cls=DummyProxyRotator, check_interval=1, timeout=0.1)

        daemon.start()
        time.sleep(0.1)
        daemon.stop()
        daemon.join(timeout=2)

        self.assertFalse(daemon.is_alive())
        self.assertTrue(len(DummyProxyRotator.successes) > 0)
