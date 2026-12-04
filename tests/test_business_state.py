"""Exercise the renderer transport independently of native connections."""
import asyncio
import json

from allfold.web.business_state import BusinessChanges


class Socket:
    def __init__(self):
        self.inbound = asyncio.Queue()
        self.outbound = asyncio.Queue()
        self.sending = asyncio.Event()
        self.unblock = asyncio.Event()
        self.block = False
        self.fail = False

    async def accept(self):
        pass

    async def receive(self):
        return await self.inbound.get()

    async def send_json(self, frame):
        if frame["type"] != "ready":
            if self.block:
                self.sending.set()
                await self.unblock.wait()
            if self.fail:
                raise OSError("fixture send failed")
        self.outbound.put_nowait(frame)

    async def close(self, code):
        self.outbound.put_nowait(code)

    async def open(self, changes):
        self.inbound.put_nowait({"type": "websocket.receive",
                                 "text": json.dumps({"type": "auth", "token": "test"})})
        task = asyncio.create_task(changes.connect(self, "test"))
        ready = await self.outbound.get()
        assert ready["type"] == "ready"
        return task


def test_slow_and_failed_clients_cannot_delay_other_clients_or_producers():
    async def exercise():
        changes = BusinessChanges(capacity=2)
        changes.start()
        await asyncio.to_thread(changes.publish, "settings")
        slow, fast, failed = Socket(), Socket(), Socket()
        tasks = [await socket.open(changes) for socket in (slow, fast, failed)]
        slow.block = failed.fail = True
        await asyncio.to_thread(changes.publish, "settings")
        await slow.sending.wait()
        assert (await fast.outbound.get())["changes"] == [{"domain": "settings"}]
        assert await failed.outbound.get() == 1011

        # The fast client's queue remains current while slow exceeds capacity.
        for key in ("journal-a", "journal-b", "journal-c"):
            await asyncio.to_thread(changes.publish, "library-cover-image", key)
            assert (await fast.outbound.get())["changes"] == [{"domain": "library-cover-image", "resource": key}]
        slow.unblock.set()
        assert (await slow.outbound.get())["changes"] == [{"domain": "settings"}]
        overflow = await slow.outbound.get()
        assert (overflow["type"], overflow["reason"]) == ("resync", "overflow")
        changes.advance_context()
        for socket in (slow, fast):
            frame = await socket.outbound.get()
            assert frame["context"] == overflow["context"] + 1
            assert frame["reason"] == "context"
        await changes.close()
        await changes.close()
        assert await slow.outbound.get() == await fast.outbound.get() == 1001
        await asyncio.gather(*tasks)

    asyncio.run(asyncio.wait_for(exercise(), timeout=5))


def test_paper_changes_coalesce_known_ids_and_signal_overflow():
    async def exercise():
        changes = BusinessChanges(capacity=2)
        changes.start()
        socket = Socket()
        task = await socket.open(changes)
        await asyncio.to_thread(changes.publish_resources, "paper", ("A", "A", "B"))
        assert (await socket.outbound.get())["changes"] == [
            {"domain": "paper", "resource": "A"}, {"domain": "paper", "resource": "B"}]
        await asyncio.to_thread(changes.publish_resources, "paper", ("A", "B", "C"))
        frame = await socket.outbound.get()
        assert frame["type"] == "resync" and frame["reason"] == "overflow" and "changes" not in frame
        await changes.close()
        await task

    asyncio.run(asyncio.wait_for(exercise(), timeout=5))
