"""Live LCD adapters, loaded only for an executing, image-backed node."""
from __future__ import annotations

import feature_catalog as catalog

from ..firmware_store import unpack_firmware_container


class ScreenUnavailable(RuntimeError):
    """No pixel buffer was obtained. Never serve a synthetic replacement."""


# These displays depend on resources outside the registered firmware. Report
# that before offering to download an image or restarting a working radio.
DISPLAY_LIMITS = {
    "p2400": "P2400 需要独立屏控器的外部图集，当前无法显示画面。",
}


def adapter(name):
    from . import avr, buttons, lamps, shared, speedlights, x3, x3pro, xr

    for devices, implementation in (
        (catalog.X3_PRO, x3pro.X3Pro),
        (catalog.X3, x3.X3),
        (catalog.X2T, buttons.X2T),
        (catalog.XPRO_II, buttons.XProII),
        (catalog.XPRO, buttons.XPro),
        ({"x1tf", "x1to"}, buttons.X1T),
        ({"x1rc", "x1rn", "x1rs"}, buttons.X1R),
        ({"xr", "xrs"}, xr.XR),
        (catalog.AVR | catalog.G1_RELAY | {"ad600", "ad600m", "x1tc", "x1tn", "x1ts"}, avr.AVR),
        ({"v860iin_g3"}, buttons.G3Speedlight),
        (catalog.DOT, buttons.Speedlight),
        (catalog.COMPACT, buttons.Pocket),
        ({"ad100", "ad200"}, shared.SharedStrobe),
        ({"ad200a", "ad200_v1", "ad300"}, buttons.Strobe),
        ({"ad400", "ad600pro", "ad600bm_g3", "ad1200"}, buttons.StudioFlash),
        (lamps.STUDIO, lamps.StudioII),
        ({"ad100proii"}, lamps.AD100II),
        ({"ad200proii_mask"}, lamps.AD200II),
        ({"luxmaster"}, lamps.LuxMaster),
        (catalog.V100, speedlights.V100),
        (catalog.IT30, speedlights.IT30),
        (catalog.X5, speedlights.IT32),
        (speedlights.COMPACT, speedlights.Compact),
    ):
        if name in devices:
            return implementation
    if name in DISPLAY_LIMITS:
        raise ScreenUnavailable(DISPLAY_LIMITS[name])
    raise ScreenUnavailable("未定位此版本的显示缓冲区。")


def attach(node, payload=None):
    if node.tier == 3 or not getattr(node, "sync_from_firmware", True):
        raise ScreenUnavailable("协议模型没有设备屏幕。")
    if payload is None:
        payload = getattr(node, "_payload", None)
        if not payload:
            image = getattr(node, "_image", None)
            if not image:
                image, _ = node.store.get_image(node.device_id, node.firmware_mode,
                                                key=node.key, options=node.options)
            if not image:
                raise ScreenUnavailable("尚未绑定已校验的设备固件。")
            payload, _ = unpack_firmware_container(image, node.store.get_module(node.device_id))
    implementation = adapter(node.device_id)
    from . import radio
    panel = implementation(node, payload)
    radio.connect(panel)
    return panel


def capture(node, event=None, *, refresh=False, battery=None):
    """Serialize CPU, input, display and RF readback on the owning node's lock."""
    with node._lock:
        if node._display_fault:
            raise ScreenUnavailable(node._display_fault)
        try:
            if node._display is None:
                node._display = attach(node)
            panel = node._display
            if not panel.frame:
                panel.apply()
            if battery is not None:
                from .adc import ADC
                if getattr(panel, "adc", None) is None:
                    panel.adc = ADC(panel)
                panel.reading = panel.adc.replay(battery)
                refresh = True
            changed = node._display_changes
            if changed:
                if changed & {"mode_link", "wireless_mode"}:
                    from .radio import seed
                    seed(panel)
                panel.synchronize(changed)
                node._display_changes = set()
            panel.mode_request = False
            if event is not None or refresh or changed:
                repeat = event.get("repeat", 1) if isinstance(event, dict) else 1
                if type(repeat) is not int or not 1 <= repeat <= 6 or (
                        repeat > 1 and event.get("key") not in ("left", "right")):
                    raise ValueError("一次只能连续转动 1 至 6 格。")
                # Keep every native input and LCD refresh in order. Transfer just
                # the last bitmap to avoid a round trip for each rapid detent.
                for _ in range(repeat):
                    panel.apply(event)
            return panel
        except ValueError:
            raise
        except Exception as exc:
            # A failed native call can leave a partial stack, invalid pointers
            # or a partially written frame. Require an explicit restart.
            reason = str(exc) if isinstance(exc, ScreenUnavailable) else f"屏幕执行停止 · {type(exc).__name__}"
            if not isinstance(exc, ScreenUnavailable) and node._display is not None and hasattr(node._display, "uc"):
                from unicorn.arm_const import UC_ARM_REG_PC
                reason += f" · PC {node._display.uc.reg_read(UC_ARM_REG_PC):#010x}"
            node._display_fault = reason
            raise ScreenUnavailable(reason) from exc
