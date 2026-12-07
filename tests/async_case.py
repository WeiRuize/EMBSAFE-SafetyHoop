from contextlib import AsyncExitStack
from unittest import IsolatedAsyncioTestCase


class AsyncCase(IsolatedAsyncioTestCase):
    """Async context cleanup on the board's ROS Humble Python 3.10."""

    async def enterAsyncContext(self, manager):
        stack = AsyncExitStack()
        result = await stack.enter_async_context(manager)
        self.addAsyncCleanup(stack.aclose)
        return result
