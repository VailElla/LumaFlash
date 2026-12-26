"""Connection-scoped BLE/serial I/O. Hardware dependencies are injected by gateway.py."""

from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass, field, replace

from protocols import amaran_mesh, godox_mesh, sidande_sis, x3pro_uart as uart, zhiyun_zybl


# INKEE is advertising-only. A generic BleakClient cannot transmit its AD elements.
GATT = {
    "godox_mesh": (godox_mesh.GODOX_MESH_PROXY_DATA_IN, godox_mesh.GODOX_MESH_PROXY_DATA_OUT),
    "amaran_mesh": (amaran_mesh.AMARAN_MESH_PROXY_DATA_IN, amaran_mesh.AMARAN_MESH_PROXY_DATA_OUT),
    "zhiyun_zybl": (zhiyun_zybl.ZHIYUN_WRITE_UUID, zhiyun_zybl.ZHIYUN_NOTIFY_UUID),
    "sidande_sis": (sidande_sis.SIS_WRITE_CHAR_UUID, sidande_sis.SIS_NOTIFY_CHAR_UUID),
    "sidande_nor": (sidande_sis.NOR_WRITE_CHAR_UUID, sidande_sis.NOR_NOTIFY_CHAR_UUID),
}
BRANDS = {
    "godox_mesh": uart.BrandMask.GODOX_MESH, "amaran_mesh": uart.BrandMask.AMARAN_MESH,
    "zhiyun_zybl": uart.BrandMask.ZHIYUN_ZYBL, "sidande_sis": uart.BrandMask.SIDANDE_SIS,
    "sidande_nor": uart.BrandMask.SIDANDE_NOR_PHOTO,
}


class LampFeedback:
    """Decode notifications on one connection. Feedback never drives the lights."""

    def __init__(self, brand, cfg):
        self.brand = brand
        self.cfg = cfg
        self.last = {}
        self.fragments = {}
        if brand == "zhiyun_zybl":
            self.parser = zhiyun_zybl.ZhiyunStreamParser()
        elif brand == "sidande_sis":
            self.parser = sidande_sis.SisStreamParser()

    def _godox(self, raw, now):
        cfg = self.cfg
        for key, (started, _) in list(self.fragments.items()):
            if now - started >= 2000:
                del self.fragments[key]

        def decode(pdus):
            return godox_mesh.mesh_reassemble_and_decrypt_proxy_pdus(
                pdus, cfg.godox_net_key, cfg.godox_app_key, cfg.godox_iv_index)

        try:
            msg = decode([raw])
        except godox_mesh.IncompleteMeshMessage as part:
            # Keep a bounded set of independent source/destination/SeqAuth
            # assemblies. A retransmitted segment occupies the same slot.
            key = part.identity
            if key not in self.fragments and len(self.fragments) >= 16:
                del self.fragments[next(iter(self.fragments))]
            _, pending = self.fragments.setdefault(key, (now, {}))
            pending[part.index] = raw
            if len(pending) != part.count:
                return
            del self.fragments[key]
            msg = decode(list(pending.values()))
        if msg.src == cfg.godox_src_addr or not msg.access_payload.startswith(
            godox_mesh.godox_encode_vendor_opcode(godox_mesh.GODOX_OPCODE_RSP)
        ):
            return
        app = msg.access_payload[3:]
        if len(app) == 8:
            godox_mesh.godox_parse_v2(app)
        else:
            godox_mesh.godox_parse_v3(app)
        yield msg.src, app

    def _decode(self, raw, now):
        if self.brand == "godox_mesh":
            yield from self._godox(raw, now)
        elif self.brand == "amaran_mesh":
            cfg = self.cfg
            msg, data = amaran_mesh.amaran_decrypt_proxy_pdu(
                raw, cfg.amaran_net_key, cfg.amaran_app_key, cfg.amaran_iv_index)
            if (msg.src != cfg.amaran_src_addr and not data[9] & 0x80
                    and amaran_mesh.amaran_decode_status(data) is not None):
                yield msg.src, data
        elif self.brand == "zhiyun_zybl":
            for frame in self.parser.feed(raw):
                if frame.msg_type == 1:
                    yield frame.cmd, frame.payload
        elif self.brand == "sidande_sis":
            for frame in self.parser.feed(raw):
                yield frame.cmd_type, bytes([frame.target_addr]) + frame.payload
        elif self.brand == "sidande_nor":
            cmd, value = sidande_sis.nor_unpack_frame(raw)
            yield cmd, value.to_bytes(4, "little")

    def feed(self, raw, now_ms):
        result = []
        try:
            for key, payload in self._decode(bytes(raw), now_ms):
                last = self.last.get(key)
                if last and last[0] == payload and now_ms - last[1] < 100:
                    continue
                if key not in self.last and len(self.last) >= 64:
                    del self.last[next(iter(self.last))]
                self.last[key] = payload, now_ms
                result.append((key, payload))
        except ValueError:
            pass  # malformed, incomplete or not a supported status
        return result


@dataclass
class Lamp:
    brand: str
    client: object
    ready_ns: int
    translator: object
    source_generation: int = -1
    seen: dict = field(default_factory=dict)


async def _close(client, errors):
    try:
        if client.is_connected:
            await client.disconnect()
    except errors as exc:
        print(f"[断开灯具失败] {exc}")


class LightPool:
    """Writes to different lamps run concurrently. Writes to one lamp stay ordered."""

    def __init__(self, session, discovered, client_factory, *, errors=(OSError, TimeoutError)):
        self.session = session
        self.errors = errors
        self.devices = [d for d in discovered if d["brand"] in GATT]
        self.client_factory = client_factory
        self.links = {}

    def _lost(self, address, client):
        lamp = self.links.get(address)
        if lamp and lamp.client is client:
            self.links.pop(address)

    async def _connect(self, device):
        addr, brand = device["address"], device["brand"]
        old = self.links.get(addr)
        if old and old.client.is_connected:
            return
        if old:
            self._lost(addr, old.client)

        def disconnected(client):
            self._lost(addr, client)

        feedback = LampFeedback(brand, self.session.translator.cfg)

        def notify(_sender, data):
            if not (addr in self.links and self.links[addr].client is client):
                return
            for key, payload in feedback.feed(data, time.monotonic_ns() // 1_000_000):
                print(f"[灯具回传 {brand} {addr}] 0x{key:04X} {payload.hex(' ').upper()}")

        client = None
        try:
            client = self.client_factory(addr, disconnected_callback=disconnected)
            await client.connect(timeout=8.0)
            try:
                await client.start_notify(GATT[brand][1], notify)
            except self.errors as exc:
                print(f"[灯具仅写入] {brand} ({addr}): {exc}")
            if not client.is_connected:
                return
            # Mesh sequences belong to the network. ZYBL mode/CCT and SIS
            # variant belong to this individual connection, even within a brand.
            tr = self.session.translator
            if brand not in ("godox_mesh", "amaran_mesh"):
                tr = type(tr)(replace(tr.cfg, sidande_is_lcp=device["detail"].get("is_lcp", False)))
            self.links[addr] = Lamp(brand, client, time.monotonic_ns(), tr)
            print(f"[已连接灯具] {brand} ({addr})")
        except asyncio.CancelledError:
            if client is not None:
                await _close(client, self.errors)
            raise
        except self.errors as exc:
            print(f"[连接失败] {brand} ({addr}): {exc}")
            if client is not None:
                await _close(client, self.errors)

    async def connect(self):
        await asyncio.gather(*(self._connect(d) for d in self.devices))

    async def maintain(self):
        while True:
            await asyncio.sleep(1)
            await self.connect()

    async def close(self):
        old, self.links = self.links, {}
        await asyncio.gather(*(_close(lamp.client, self.errors) for lamp in old.values()))

    async def _write(self, addr, lamp, packets, active):
        try:
            for pkt in packets:
                if pkt.brand != lamp.brand or pkt.transport == "MESH_ADV_0x2A":
                    continue
                for raw in pkt.raw_frames:
                    if not active() or self.links.get(addr) is not lamp or not lamp.client.is_connected:
                        return
                    await lamp.client.write_gatt_char(GATT[lamp.brand][0], raw, response=lamp.brand == "zhiyun_zybl")
        except self.errors as exc:
            print(f"[写入失败，丢弃旧帧] {lamp.brand} ({addr}): {exc}")
            self._lost(addr, lamp.client)
            await _close(lamp.client, self.errors)

    async def receive(self, chunk, at_ns, active):
        if not active():
            return
        # Arrival time excludes a replacement installed while input was queued.
        # Object identity also excludes replacements between chunks, even when
        # both notifications share the same clock reading.
        ready = tuple((addr, lamp) for addr, lamp in self.links.items() if lamp.ready_ns <= at_ns)
        for frame, obj, recipients, record, duplicate in self.session.incoming(
                chunk, at_ns=at_ns, recipients=ready):
            if not active():
                return
            if isinstance(obj, (uart.B8EventFlashPulse, uart.BAEventTimelineDrive)):
                writes = []
                for addr, lamp in recipients:
                    mask = BRANDS[lamp.brand]
                    if self.links.get(addr) is not lamp or not obj.brand_mask & mask:
                        continue
                    if lamp.source_generation != self.session.generation:
                        lamp.seen.clear()
                        lamp.translator.reset_link()
                        lamp.source_generation = self.session.generation
                    if lamp.seen.get(frame.cmd) is record:
                        continue
                    lamp.seen[frame.cmd] = record
                    packets = record.mesh_packets.get(lamp.brand)
                    if packets is None:
                        packets = lamp.translator.translate(replace(obj, brand_mask=int(mask)))
                        if lamp.translator is self.session.translator:
                            record.mesh_packets[lamp.brand] = packets
                    writes.append(self._write(addr, lamp, packets, active))
                if writes:
                    await asyncio.gather(*writes)
            elif frame.is_ack:
                print(f"[X3 Pro ACK] F0 {frame.cmd:02X}")
            elif obj is not None and not duplicate:
                print(f"[X3 Pro 0x{frame.cmd:02X}] {obj}")


class SourceLink:
    """A new transport session may listen again, but must never replay an upload or test flash."""

    def __init__(self, pool, compiled):
        self.pool = pool
        self.pending = tuple(compiled)

    async def _serve(self, read, write, interval, active):
        self.pool.session.reset_link()

        async def listen():
            while active():
                data, at_ns = await read()
                if data:
                    await self.pool.receive(data, at_ns, active)
            raise ConnectionError("X3 Pro disconnected")

        async def upload():
            # Once the first write is attempted even a truncated program must
            # be deliberately restarted from step zero, never resumed mid-link.
            if not active():
                raise ConnectionError("X3 Pro disconnected before upload")
            frames, self.pending = self.pending, ()
            for cmd in frames:
                if not active():
                    raise ConnectionError("X3 Pro disconnected during upload")
                await write(cmd.frame)
                await asyncio.sleep(interval)

        tasks = [asyncio.create_task(listen()), asyncio.create_task(upload())]
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.pool.session.reset_link()

    async def ble(self, client_factory, address):
        queue = asyncio.Queue(maxsize=64)
        closed = asyncio.Event()

        def notify(_sender, data):
            if closed.is_set():
                return
            if queue.full():
                closed.set()  # do not splice an incomplete stream after overflow
                return
            queue.put_nowait((bytes(data), time.monotonic_ns()))

        async def read():
            try:
                return await asyncio.wait_for(queue.get(), timeout=0.25)
            except asyncio.TimeoutError:
                return b"", 0

        async with client_factory(address, disconnected_callback=lambda _: closed.set()) as client:
            async def write(raw):
                await client.write_gatt_char(godox_mesh.GODOX_FLASH_CTRL_WRITE, raw, response=True)

            try:
                await client.start_notify(godox_mesh.GODOX_FLASH_CTRL_NOTIFY, notify)
                await self._serve(read, write, 0.04, lambda: not closed.is_set() and client.is_connected)
            finally:
                closed.set()

    async def serial(self, serial_factory, port):
        with serial_factory(port, baudrate=uart.X3PRO_UART_BAUD, timeout=0.05, write_timeout=1) as device:
            device.reset_input_buffer()

            loop = asyncio.get_running_loop()
            stopped = threading.Event()
            queue = asyncio.Queue(maxsize=1024)

            def enqueue(data, at_ns):
                if stopped.is_set():
                    return
                if queue.full():
                    stopped.set()  # discard the link rather than splice two partial frames
                    return
                queue.put_nowait((data, at_ns))

            def reader():
                # read(64) can wait 50 ms and erase several 5 ms boundaries.
                # Keep reading while the event loop encodes Mesh or awaits GATT.
                try:
                    while device.is_open and not stopped.is_set():
                        data = device.read(1)
                        if data:
                            loop.call_soon_threadsafe(enqueue, data, time.monotonic_ns())
                except Exception as exc:
                    loop.call_soon_threadsafe(enqueue, exc, 0)
                else:
                    loop.call_soon_threadsafe(enqueue, ConnectionError("X3 Pro serial closed"), 0)

            async def read():
                data, at_ns = await queue.get()
                if isinstance(data, Exception):
                    raise data
                return data, at_ns

            async def write(raw):
                if device.write(raw) != len(raw):
                    raise ConnectionError("Incomplete serial frame")

            task = asyncio.create_task(asyncio.to_thread(reader))
            try:
                await self._serve(read, write, 0.03, lambda: device.is_open and not stopped.is_set())
            finally:
                stopped.set()
                await task  # finish the bounded read before closing the port
