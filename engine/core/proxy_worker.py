import threading
import urllib.request
import logging
from typing import Any

logger = logging.getLogger(__name__)

class ProxySourceWorker(threading.Thread):
    """
    A background thread that periodically fetches fresh proxies from a given HTTP URL
    and loads them into the provided proxy rotator class.
    """
    def __init__(
        self,
        source_url: str,
        update_interval: int,
        proxy_rotator_cls: Any,
        proxy_mode: str = "Rotating Proxies"
    ):
        super().__init__(daemon=True, name="ProxySourceWorkerThread")
        self.source_url = source_url
        self.update_interval = update_interval
        self.proxy_rotator_cls = proxy_rotator_cls
        self.proxy_mode = proxy_mode
        self._stop_event = threading.Event()

    def run(self) -> None:
        logger.info(f"ProxySourceWorker started. Fetching from {self.source_url} every {self.update_interval}s.")
        while not self._stop_event.is_set():
            try:
                self._fetch_and_update()
            except Exception as e:
                logger.error(f"ProxySourceWorker failed to update proxies: {e}")

            # Wait for update_interval, but allow quick shutdown
            self._stop_event.wait(self.update_interval)

    def _fetch_and_update(self) -> None:
        req = urllib.request.Request(self.source_url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=10) as response:
            data = response.read().decode('utf-8')

        proxies = [
            line.strip()
            for line in data.splitlines()
            if line.strip() and not line.startswith('#')
        ]

        if proxies:
            self.proxy_rotator_cls.load(proxies, mode=self.proxy_mode)
            logger.info(f"ProxySourceWorker successfully loaded {len(proxies)} proxies from {self.source_url}")
        else:
            logger.warning(f"ProxySourceWorker received empty proxy list from {self.source_url}")

    def stop(self) -> None:
        """Signals the worker thread to stop."""
        self._stop_event.set()

import socket
import concurrent.futures

class ProxyHealthDaemon(threading.Thread):
    """
    Automated Proxy Health Checker
    Runs in the background and actively health-checks all loaded proxies
    in the ProxyRotator via concurrent TCP connect_ex requests.
    """
    def __init__(self, proxy_rotator_cls: Any, check_interval: int = 60, timeout: float = 5.0, max_workers: int = 10):
        super().__init__(daemon=True, name="ProxyHealthDaemonThread")
        self.proxy_rotator_cls = proxy_rotator_cls
        self.check_interval = check_interval
        self.timeout = timeout
        self.max_workers = max_workers
        self._stop_event = threading.Event()

    def run(self) -> None:
        logger.info(f"ProxyHealthDaemon started. Checking every {self.check_interval}s with {self.max_workers} workers.")
        while not self._stop_event.is_set():
            try:
                self._check_proxies()
            except Exception as e:
                logger.error(f"ProxyHealthDaemon encountered an error: {e}")

            self._stop_event.wait(self.check_interval)

    def _check_proxies(self) -> None:
        if not hasattr(self.proxy_rotator_cls, '_proxies'):
            return

        with self.proxy_rotator_cls._lock:
            proxies_to_check = list(self.proxy_rotator_cls._proxies)

        if not proxies_to_check:
            return

        with concurrent.futures.ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            futures = {
                executor.submit(self._check_single_proxy, proxy): proxy
                for proxy in proxies_to_check
            }

            for future in concurrent.futures.as_completed(futures):
                proxy = futures[future]
                try:
                    is_healthy = future.result()
                    if is_healthy:
                        self.proxy_rotator_cls.report_success(proxy)
                    else:
                        self.proxy_rotator_cls.report_failure(proxy)
                except Exception as e:
                    logger.warning(f"Health check failed for {proxy}: {e}")
                    self.proxy_rotator_cls.report_failure(proxy)

    def _check_single_proxy(self, proxy_str: str) -> bool:
        """
        Extract IP and port from proxy string and perform a TCP socket test.
        Handles ip:port, user:pass@ip:port, and ip:port:user:pass.
        """
        try:
            # Strip scheme if present
            address = proxy_str
            if '://' in address:
                address = address.split('://', 1)[1]

            # Handle user:pass@ip:port
            if '@' in address:
                address = address.split('@', 1)[1]

            # Split by colons
            parts = address.split(':')
            if len(parts) < 2:
                return False

            host = parts[0]
            port = int(parts[1])

            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(self.timeout)
                result = s.connect_ex((host, port))
                return result == 0
        except Exception:
            return False

    def stop(self) -> None:
        """Signals the daemon to stop."""
        self._stop_event.set()
