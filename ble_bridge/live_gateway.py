"""Connection-scoped BLE/serial I/O. Hardware dependencies are injected by gateway.py."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, replace

from protocols import amaran_mesh, godox_mesh, sidande_sis, x3pro_uart as uart, zhiyun_zybl


# INKEE is advertising-only. A generic BleakClient cannot transmit its AD elements.
GATT = {
    "godox_mesh": (godox_mesh.GODOX_MESH_PROXY_DATA_IN, godox_mesh.GODOX_MESH_PROXY_DATA_OUT),
    "amaran_mesh": (amaran_mesh.AMARAN_MESH_PROXY_DATA_IN, amaran_mesh.AMARAN_MESH_PROXY_DATA_OUT),
    "zhiyun_zybl": (zhiyun_zybl.ZHIYUN_WRITE_UUID, zhiyun_zybl.ZHIYUN_NOTIFY_UUID),
    "sidande_sis": (sidande_sis.SIS_WRITE_CHAR_UUID, sidande_sis.SIS_NOTIFY_CHAR_UUID),
    "sidande_nor": (sidande_sis.NOR_WRITE_CHAR_UUID, sidande_sis.NOR_NOTIFY_CHAR_UUID),
}


class LampFeedback:
    """Decode notifications on one connection. Feedback never drives the lights."""

    def __init__(self, brand, cfg):
        self.brand = brand
        self.cfg = cfg
        self.last = None
        self.fragments = []
        self.started = 0
        if brand == "zhiyun_zybl":
            self.parser = zhiyun_zybl.ZhiyunStreamParser()
        elif brand == "sidande_sis":
            self.parser = sidande_sis.SisStreamParser()

    def _godox(self, raw, now):
        if now - self.started >= 2000 or len(self.fragments) >= 32:
            self.fragments.clear()
        cfg = self.cfg
        # Choose a new assembly if the next message superseded a lost fragment.
        for pending in (self.fragments, []):
            try:
                msg = godox_mesh.mesh_reassemble_and_decrypt_proxy_pdus(
                    pending + [raw], cfg.godox_net_key, cfg.godox_app_key, cfg.godox_iv_index)
            except godox_mesh.IncompleteMeshMessage:
                if not pending:
                    self.started = now
                if raw not in pending:
                    pending.append(raw)
                self.fragments = pending
                return
            except ValueError:
                if not pending:
                    return
                self.fragments.clear()
            else:
                self.fragments.clear()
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
                return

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
                if self.last and self.last[:2] == (key, payload) and now_ms - self.last[2] < 100:
                    continue
                self.last = key, payload, now_ms
                result.append((key, payload))
        except ValueError:
            pass  # malformed, incomplete or not a supported status
        return result


@dataclass
class Lamp:
    brand: str
    client: object
    ready_ns: int
    lcp: bool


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
        self._recipients = ()

    def _lost(self, address, client):
        lamp = self.links.get(address)
        if lamp and lamp.client is client:
            self.links.pop(address)
            self.session.reset_lamps()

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
            self.links[addr] = Lamp(brand, client, time.monotonic_ns(), device["detail"].get("is_lcp", False))
            self.session.reset_lamps()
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

    async def _write(self, addr, lamp, event, active):
        packets = event.packets
        if lamp.lcp and lamp.brand == "sidande_sis" and any(p.brand == lamp.brand for p in packets):
            # Produce only the LCP alternative. Do not consume another Mesh/ZYBL sequence.
            tr = self.session.translator
            lcp = type(tr)(replace(tr.cfg, sidande_is_lcp=True))
            obj = replace(event.payload, brand_mask=int(uart.BrandMask.SIDANDE_SIS))
            packets = (lcp.translate_flash_pulse(obj) if isinstance(obj, uart.B8EventFlashPulse)
                       else lcp.translate_drive_event(obj))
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
        # Source notifications are queued independently of lamp reconnections.
        # Start a fresh cache at the *arrival* boundary too. A stale event may
        # update an older lamp but cannot prime a replacement's CCT/duplicate state.
        recipients = [(addr, lamp) for addr, lamp in self.links.items() if lamp.ready_ns <= at_ns]
        generation = tuple((addr, lamp.ready_ns) for addr, lamp in recipients)
        if generation != self._recipients:
            self.session.reset_lamps()
            self._recipients = generation
        for event in self.session.feed(chunk, now_ms=at_ns // 1_000_000):
            if not active():
                return
            if event.packets:
                await asyncio.gather(*(self._write(addr, lamp, event, active)
                                       for addr, lamp in recipients))
            elif event.frame.is_ack:
                print(f"[X3 Pro ACK] F0 {event.frame.cmd:02X}")
            elif event.payload is not None:
                print(f"[X3 Pro 0x{event.frame.cmd:02X}] {event.payload}")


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

            async def read():
                data = await asyncio.to_thread(device.read, 64)
                return data, time.monotonic_ns()

            async def write(raw):
                if device.write(raw) != len(raw):
                    raise ConnectionError("Incomplete serial frame")

            await self._serve(read, write, 0.03, lambda: device.is_open)
