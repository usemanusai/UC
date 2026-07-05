
import threading
import urllib.request
import logging
import socket
import concurrent.futures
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


class ProxyHealthDaemon(threading.Thread):
    """
    A background thread that periodically checks the TCP health of proxies loaded in the proxy rotator.
    """
    def __init__(self, proxy_rotator_cls: Any, check_interval: int = 60, timeout: float = 5.0):
        super().__init__(daemon=True, name="ProxyHealthDaemonThread")
        self.proxy_rotator_cls = proxy_rotator_cls
        self.check_interval = check_interval
        self.timeout = timeout
        self._stop_event = threading.Event()

    def run(self) -> None:
        logger.info(f"ProxyHealthDaemon started. Checking every {self.check_interval}s.")
        while not self._stop_event.is_set():
            if self.proxy_rotator_cls.is_loaded():
                try:
                    self._check_all_proxies()
                except Exception as e:
                    logger.error(f"ProxyHealthDaemon failed to check proxies: {e}")
            self._stop_event.wait(self.check_interval)

    def _check_proxy(self, proxy: str) -> None:
        # Parse host and port from proxy string
        # Proxy string format could be IP:PORT, user:pass@IP:PORT, IP:PORT:user:pass, or scheme://...
        raw = proxy
        if '://' in raw:
            raw = raw.split('://', 1)[1]

        # Handle user:pass@host:port
        if '@' in raw:
            raw = raw.split('@', 1)[1]

        parts = raw.split(':')
        try:
            if len(parts) >= 4:
                # Handle host:port:user:pass format
                host = parts[0]
                port = int(parts[1])
            elif len(parts) >= 2:
                # Handle host:port
                host = parts[0]
                port = int(parts[1])
            else:
                raise ValueError
        except (ValueError, IndexError):
            logger.warning(f"ProxyHealthDaemon: Malformed proxy string: {proxy}")
            return

        is_open = False
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(self.timeout)
                result = s.connect_ex((host, port))
                if result == 0:
                    is_open = True
        except Exception:
            pass

        if is_open:
            self.proxy_rotator_cls.report_success(proxy)
        else:
            self.proxy_rotator_cls.report_failure(proxy)

    def _check_all_proxies(self) -> None:
        with self.proxy_rotator_cls._lock:
            proxies_to_check = list(self.proxy_rotator_cls._proxies)

        if not proxies_to_check:
            return

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(32, len(proxies_to_check))) as executor:
            executor.map(self._check_proxy, proxies_to_check)

    def stop(self) -> None:
        """Signals the worker thread to stop."""
        self._stop_event.set()
