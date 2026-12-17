"""Run Iroh and LAN discovery on a dedicated loop, independent of UI and inference."""
import asyncio
from concurrent.futures import Future
import inspect
import threading
import time


class Network:
    def __init__(self, home, name, notify, host=None, *,
                 ai_handler=None, ai_available=lambda: False, discovery_port=None, on_event=None, internet=False):
        from .node import Node

        ready = Future()
        self.loop, self.internet = None, internet

        async def run():
            self.shutdown = asyncio.Event()
            self.loop = asyncio.get_running_loop()
            kwargs = {"ai_handler": ai_handler, "ai_available": ai_available, "on_event": on_event,
                      "internet": internet}
            if discovery_port is not None:
                kwargs["discovery_port"] = discovery_port
            self.node = Node(home, name, notify, **kwargs)
            try:
                async with asyncio.timeout(12):
                    ready.set_result(await self.node.start(host))
                await self.shutdown.wait()
            finally:
                await self.node.close()

        def main():
            try:
                asyncio.run(run())
            except Exception as error:
                if not ready.done():
                    ready.set_exception(error)
                else:
                    msg = f"Peer network stopped ({type(error).__name__})."
                    notify(msg)
                    if on_event is not None:
                        on_event(("system", "warn", f"Warning: Connection interrupted. {msg}"))

        self.thread = threading.Thread(target=main, name="Raven LAN")
        self.thread.start()
        try:
            self.id = ready.result(15)
        except BaseException:
            self.close()
            raise

    def submit(self, action):
        async def perform():
            result = action(self.node)
            return await result if inspect.isawaitable(result) else result

        if not self.thread.is_alive():
            raise ConnectionError("Offline. Enter /online to reconnect.")
        return asyncio.run_coroutine_threadsafe(perform(), self.loop)

    def call(self, action, timeout=40, *, cancel=None):
        future = self.submit(action)
        deadline = time.monotonic() + timeout
        try:
            while True:
                if cancel is not None and cancel.is_set():
                    raise KeyboardInterrupt
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                try:
                    return future.result(min(0.15, remaining))
                except TimeoutError:
                    if future.done() or time.monotonic() >= deadline:
                        raise
        except BaseException:
            future.cancel()
            raise

    def close(self):
        if self.thread.is_alive() and self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.shutdown.set)
        self.thread.join(15)
        if self.thread.is_alive():
            raise RuntimeError("Network shutdown did not finish.")
