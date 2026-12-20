"""One more try for a page visit that broke on the network."""

from collections.abc import Awaitable, Callable


class NetworkError(ConnectionError):
    """The connection broke before any document came; the only failure tried again."""


async def retried[T](visit: Callable[[], Awaitable[T]]) -> T:
    """Run the visit; after a network error run it once more, and only once.

    A time limit, a refused address or a bot protection page is an answer, not an
    accident: asking again would only load the site twice.
    """
    try:
        return await visit()
    except NetworkError:
        return await visit()
