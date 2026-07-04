import threading
import logging
import socket
import concurrent.futures
from typing import Any
import time

logger = logging.getLogger(__name__)

class ProxyHealthDaemon(threading.Thread):
    """
    A background daemon that periodically checks the TCP health of loaded proxies
    in the ProxyRotator.

    It uses a ThreadPoolExecutor to check multiple proxies concurrently via socket.connect_ex.
    For failing proxies, it calls ProxyRotator.report_failure(proxy_str).
    For healthy proxies, it calls ProxyRotator.report_success(proxy_str).
    """

    def __init__(self, proxy_rotator_cls: Any, check_interval: int = 60, timeout: int = 5):
        super().__init__(daemon=True, name="ProxyHealthDaemonThread")
        self.proxy_rotator_cls = proxy_rotator_cls
        self.check_interval = check_interval
        self.timeout = timeout
        self._stop_event = threading.Event()

    def run(self) -> None:
        logger.info(f"ProxyHealthDaemon started. Checking proxies every {self.check_interval}s.")
        while not self._stop_event.is_set():
            try:
                self._check_proxies()
            except Exception as e:
                logger.error(f"ProxyHealthDaemon encountered an error: {e}")

            # Wait for check_interval, but allow quick shutdown
            self._stop_event.wait(self.check_interval)

    def _check_proxies(self) -> None:
        proxies = self.proxy_rotator_cls._proxies.copy() if hasattr(self.proxy_rotator_cls, '_proxies') else []
        if not proxies:
            return

        def check_proxy(proxy_str: str) -> None:
            if self._stop_event.is_set():
                return

            # Simple parsing for host and port
            # E.g., user:pass@127.0.0.1:8080 or 127.0.0.1:8080 or http://127.0.0.1:8080
            clean_proxy = proxy_str
            if "://" in clean_proxy:
                clean_proxy = clean_proxy.split("://")[-1]
            if "@" in clean_proxy:
                clean_proxy = clean_proxy.split("@")[-1]

            parts = clean_proxy.split(":")
            if len(parts) >= 2:
                host = parts[0]
                try:
                    port = int(parts[1])
                    is_alive = False
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                        s.settimeout(self.timeout)
                        result = s.connect_ex((host, port))
                        is_alive = (result == 0)

                    if is_alive:
                        self.proxy_rotator_cls.report_success(proxy_str)
                    else:
                        self.proxy_rotator_cls.report_failure(proxy_str)
                except ValueError:
                    logger.warning(f"ProxyHealthDaemon could not parse port in: {proxy_str}")
                except Exception as e:
                    self.proxy_rotator_cls.report_failure(proxy_str)

        # Concurrently check proxies
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
            futures = [executor.submit(check_proxy, p) for p in proxies]
            concurrent.futures.wait(futures)

    def stop(self) -> None:
        """Signals the daemon to stop."""
        self._stop_event.set()
