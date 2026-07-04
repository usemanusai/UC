import unittest
from unittest.mock import patch, MagicMock
from engine.core.proxy_health import ProxyHealthDaemon

class MockProxyRotator:
    def __init__(self):
        self._proxies = ["http://127.0.0.1:8080", "user:pass@127.0.0.2:8081", "127.0.0.3:8082"]
        self.successes = []
        self.failures = []

    def report_success(self, proxy_str):
        self.successes.append(proxy_str)

    def report_failure(self, proxy_str):
        self.failures.append(proxy_str)

class TestProxyHealthDaemon(unittest.TestCase):
    def setUp(self):
        self.rotator = MockProxyRotator()
        # Set interval high so thread doesn't loop during single tick test
        self.daemon = ProxyHealthDaemon(proxy_rotator_cls=self.rotator, check_interval=3600, timeout=1)

    @patch('engine.core.proxy_health.socket.socket')
    def test_check_proxies_success_and_failure(self, mock_socket_cls):
        # Create a mock socket instance
        mock_socket = MagicMock()

        # Configure socket context manager return value
        mock_socket.__enter__.return_value = mock_socket

        # Define side effect to simulate connect_ex behavior
        # 127.0.0.1:8080 (0 = success)
        # 127.0.0.2:8081 (111 = connection refused, failure)
        # 127.0.0.3:8082 (0 = success)

        def mock_connect_ex(addr):
            host, port = addr
            if host == "127.0.0.1" and port == 8080:
                return 0
            elif host == "127.0.0.2" and port == 8081:
                return 111
            elif host == "127.0.0.3" and port == 8082:
                return 0
            return 111

        mock_socket.connect_ex.side_effect = mock_connect_ex
        mock_socket_cls.return_value = mock_socket

        # Run the internal check method once
        self.daemon._check_proxies()

        # Check successes and failures
        self.assertIn("http://127.0.0.1:8080", self.rotator.successes)
        self.assertIn("127.0.0.3:8082", self.rotator.successes)
        self.assertEqual(len(self.rotator.successes), 2)

        self.assertIn("user:pass@127.0.0.2:8081", self.rotator.failures)
        self.assertEqual(len(self.rotator.failures), 1)

    @patch('engine.core.proxy_health.socket.socket')
    def test_check_proxies_timeout(self, mock_socket_cls):
        # Simulate socket timeout (connect_ex throws socket.timeout or other exception)
        mock_socket = MagicMock()
        mock_socket.__enter__.return_value = mock_socket

        import socket
        mock_socket.connect_ex.side_effect = socket.timeout("timed out")
        mock_socket_cls.return_value = mock_socket

        self.daemon._check_proxies()

        # All proxies should be reported as failed
        self.assertEqual(len(self.rotator.successes), 0)
        self.assertEqual(len(self.rotator.failures), 3)
        self.assertIn("http://127.0.0.1:8080", self.rotator.failures)
        self.assertIn("user:pass@127.0.0.2:8081", self.rotator.failures)
        self.assertIn("127.0.0.3:8082", self.rotator.failures)

if __name__ == '__main__':
    unittest.main()
