"""The rate-limited, retrying HTTP client that every source request goes through."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from types import TracebackType
from typing import Self

import httpx

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 30.0
BACKOFF_SECONDS = (1.0, 2.0, 4.0)  # one entry per retry
MAX_RETRY_AFTER_SECONDS = 120.0
FORBIDDEN_HOSTS = frozenset({"jobs.ashbyhq.com"})


class FetchFailed(Exception):
    """A request gave no usable answer; `http_status` is None if none arrived.

    `outage` is True if the cause lies with the whole site or our network, not with the URL.
    """

    def __init__(
        self, message: str, http_status: int | None = None, *, outage: bool = False
    ) -> None:
        super().__init__(message)
        self.http_status = http_status
        self.outage = outage


class SourceClient:
    """One HTTP client and one global rate limit, shared by a whole run."""

    def __init__(
        self,
        user_agent: str,
        rate_per_sec: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not rate_per_sec > 0:
            raise ValueError("rate_per_sec must be positive")
        self._interval = 1 / rate_per_sec
        self._clock = clock
        self._sleep = sleep
        self._slot_lock = asyncio.Lock()
        self._next_slot = clock()
        self._client = httpx.AsyncClient(
            headers={"User-Agent": user_agent},
            timeout=TIMEOUT_SECONDS,
            follow_redirects=False,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self._client.aclose()

    async def get(self, url: str) -> httpx.Response:
        """GET `url`, retrying 429 and 5xx; return the last response, whatever its status.

        Redirects are not followed. Transport errors raise `httpx.HTTPError`.
        """
        if httpx.URL(url).host in FORBIDDEN_HOSTS:
            raise FetchFailed(f"requests to {httpx.URL(url).host} are forbidden")
        for backoff in BACKOFF_SECONDS:
            response = await self._get_once(url)
            if response.status_code != 429 and not response.is_server_error:
                return response
            retry_after = _retry_after_seconds(response)
            if retry_after > MAX_RETRY_AFTER_SECONDS:
                logger.warning("Not retrying %s: Retry-After is %.0f s", url, retry_after)
                return response
            wait = max(backoff, retry_after)
            logger.info("HTTP %d from %s, retrying in %.0f s", response.status_code, url, wait)
            await self._sleep_until(self._clock() + wait)
        return await self._get_once(url)

    async def _get_once(self, url: str) -> httpx.Response:
        async with self._slot_lock:
            await self._sleep_until(self._next_slot)
            # From the clock, not the old slot, so a late wake-up can't shorten a gap.
            self._next_slot = self._clock() + self._interval
        return await self._client.get(url)

    async def _sleep_until(self, deadline: float) -> None:
        while (remaining := deadline - self._clock()) > 0:
            await self._sleep(remaining)


def _retry_after_seconds(response: httpx.Response) -> float:
    """Read `Retry-After`, in seconds or as an HTTP date; 0 if absent or invalid."""
    value = response.headers.get("Retry-After", "").strip()
    if value.isascii() and value.isdigit():
        return float(value)
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(0.0, (moment - datetime.now(UTC)).total_seconds())
