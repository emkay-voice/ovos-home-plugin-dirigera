"""ovos-home-plugin-dirigera: IKEA's DIRIGERA hub as a brand of the home.

IKEA lights, outlets, blinds, air purifiers, sensors and remotes, with the
rooms and scenes from the IKEA Home smart app, in the one home of
ovos-PHAL-plugin-home – all in the house: DIRIGERA needs no internet, and
nothing here leaves the LAN.

DIRIGERA's local API isn't documented by IKEA; it is the one the community
has worked out and the `dirigera` library speaks (REST on port 8443 and a
websocket for events). A firmware update could change it.

Pairing is the hub's own: the house finds the hub on the network, says
"press the button on the hub", and keeps the token it gets.
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Callable, Optional

from ovos_phal_plugin_home import BrandError, BrandHome, Device, FoundHub, HomeBrand, Result, Room, Scene
from ovos_utils.log import LOG

#: how long pairing waits for the button
PAIR_SECONDS = 90


def _pct(v) -> Optional[int]:
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        return None


def to_device(raw: dict) -> Optional[Device]:
    """A DIRIGERA device as the contract wants it, or None for what isn't one."""
    t = raw.get("deviceType") or raw.get("type")
    a = raw.get("attributes", {}) or {}
    can = set((raw.get("capabilities") or {}).get("canReceive") or [])
    name = a.get("customName") or a.get("model") or raw.get("id")
    room = (raw.get("room") or {}).get("id")
    caps: dict[str, dict] = {}
    state: dict[str, Any] = {}
    kind = None
    if t == "light":
        kind = "light"
        caps["on_off"] = {}
        state["on"] = bool(a.get("isOn"))
        if "lightLevel" in can or "lightLevel" in a:
            caps["brightness"] = {}
            if a.get("lightLevel") is not None:
                state["brightness"] = _pct(a["lightLevel"])
        if "colorTemperature" in can:
            lo, hi = a.get("colorTemperatureMax"), a.get("colorTemperatureMin")   # IKEA has them reversed
            if lo and hi:
                lo, hi = sorted((int(lo), int(hi)))
            caps["color_temp"] = {"min": lo or 2200, "max": hi or 4000}
            if a.get("colorTemperature"):
                state["color_temp"] = int(a["colorTemperature"])
        if "colorHue" in can:
            caps["color"] = {}
            if a.get("colorHue") is not None:
                state["color"] = {"h": _pct(a["colorHue"]), "s": _pct(float(a.get("colorSaturation", 0)) * 100)}
    elif t == "outlet":
        kind = "outlet"
        caps["on_off"] = {}
        state["on"] = bool(a.get("isOn"))
        if a.get("currentActivePower") is not None:
            caps["power"] = {}
            state["power"] = round(float(a["currentActivePower"]), 1)
        if a.get("totalEnergyConsumed") is not None:
            caps["energy"] = {}
            state["energy"] = round(float(a["totalEnergyConsumed"]), 2)
    elif t == "blinds":
        kind = "blind"
        caps["position"] = {}
        level = a.get("blindsCurrentLevel")
        if level is not None:
            state["position"] = 100 - _pct(level)       # IKEA: 0 = up (open), 100 = down
    elif t == "airPurifier":
        kind = "air_purifier"
        caps["on_off"] = {}
        caps["mode"] = {"modes": ["auto", "low", "medium", "high"]}
        mode = a.get("fanMode")
        state["on"] = mode not in (None, "off")
        if mode and mode != "off":
            state["mode"] = mode
        if a.get("currentPM25") is not None:
            caps["pm25"] = {}
            state["pm25"] = a["currentPM25"]
    elif t in ("environmentSensor", "openCloseSensor", "motionSensor", "waterSensor",
               "lightSensor", "occupancySensor"):
        kind = "sensor"
        for src, cap, field in (("currentTemperature", "temperature", "temperature"),
                                ("currentRH", "humidity", "humidity"),
                                ("currentPM25", "pm25", "pm25"),
                                ("currentCO2", "co2", "co2"),
                                ("vocIndex", "voc", "voc"),
                                ("illuminance", "illuminance", "illuminance")):
            if a.get(src) is not None:
                caps[cap] = {}
                state[field] = a[src]
        if "isOpen" in a:
            caps["contact"] = {}
            state["open"] = bool(a["isOpen"])
        if "isDetected" in a:
            caps["motion"] = {}
            state["motion"] = bool(a["isDetected"])
        if "waterLeakDetected" in a:
            caps["leak"] = {}
            state["leak"] = bool(a["waterLeakDetected"])
    elif t == "controller":
        kind = "button"
        caps["button"] = {}
    if kind is None:
        return None
    if a.get("batteryPercentage") is not None:
        caps["battery"] = {}
        state["battery"] = a["batteryPercentage"]
    return Device(raw["id"], name, kind, caps, state, room, bool(raw.get("isReachable", True)))


#: attribute DIRIGERA reports -> (state field, how to read it)
CHANGES: dict[str, tuple[str, Callable]] = {
    "isOn": ("on", bool), "lightLevel": ("brightness", _pct), "colorTemperature": ("color_temp", int),
    "currentActivePower": ("power", lambda v: round(float(v), 1)),
    "totalEnergyConsumed": ("energy", lambda v: round(float(v), 2)),
    "blindsCurrentLevel": ("position", lambda v: 100 - _pct(v)),
    "currentTemperature": ("temperature", float), "currentRH": ("humidity", float),
    "currentPM25": ("pm25", float), "currentCO2": ("co2", float), "vocIndex": ("voc", float),
    "illuminance": ("illuminance", float), "isOpen": ("open", bool), "isDetected": ("motion", bool),
    "waterLeakDetected": ("leak", bool), "batteryPercentage": ("battery", float),
}
#: state field turning true/false -> events
EVENTS = {"open": ("contact.opened", "contact.closed"), "motion": ("motion.detected", "motion.cleared"),
          "leak": ("leak.detected", "leak.cleared")}
PRESS = {"singlePress": "press", "doublePress": "double", "longPress": "long", "release": "release"}


def patches(dev: Device, values: dict, transition_ms: Optional[int]) -> list[dict]:
    """DIRIGERA's PATCH bodies for the contract's values, one attribute each."""
    out = []
    extra = {"transitionTime": int(transition_ms)} if transition_ms else {}
    if dev.kind == "air_purifier":
        if values.get("on") is False:
            return [{"attributes": {"fanMode": "off"}}]
        mode = values.get("mode") or (dev.state.get("mode") or "auto" if values.get("on") else None)
        return [{"attributes": {"fanMode": mode}}] if mode else []
    if "brightness" in values:
        out.append({"attributes": {"lightLevel": max(1, int(values["brightness"]))}, **extra})
    if "color_temp" in values:
        out.append({"attributes": {"colorTemperature": int(values["color_temp"])}, **extra})
    if "color" in values:
        out.append({"attributes": {"colorHue": values["color"]["h"],
                                   "colorSaturation": round(values["color"]["s"] / 100, 2)}, **extra})
    if "position" in values:
        out.append({"attributes": {"blindsTargetLevel": 100 - int(values["position"])}})
    if "on" in values:
        on = {"attributes": {"isOn": bool(values["on"])}}
        # on first, so a dimmed lamp comes on at its new level; off last
        out = [on, *out] if values["on"] else [*out, on]
    return out


class DirigeraBrand(HomeBrand):
    name = "dirigera"
    display_name = "IKEA DIRIGERA"
    pairs = True

    def __init__(self, config: Optional[dict] = None, storage=None, hub_factory=None):
        super().__init__(config, storage)
        self._factory = hub_factory or self._real_hub
        self.hub = None
        self.devices: dict[str, Device] = {}
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    # ---- pairing ------------------------------------------------------------

    @property
    def host(self) -> str:
        return self.config.get("host") or (self.storage.get("host") if self.storage else "") or ""

    @property
    def token(self) -> str:
        return self.config.get("token") or (self.storage.get("token") if self.storage else "") or ""

    @property
    def paired(self) -> bool:
        return bool(self.host and self.token)

    @property
    def hosts(self) -> list[str]:
        return [self.host] if self.host else []

    @staticmethod
    def _real_hub(token, host):
        from dirigera import Hub
        return Hub(token=token, ip_address=host)

    async def discover(self) -> list[FoundHub]:
        if self.config.get("host"):
            return [FoundHub(self.config["host"], "DIRIGERA", self.config["host"], self.paired)]
        return await asyncio.get_running_loop().run_in_executor(None, self._browse)

    def _browse(self) -> list[FoundHub]:
        """DIRIGERA announces itself on mDNS as _ihsp._tcp."""
        try:
            from zeroconf import ServiceBrowser, Zeroconf
        except ImportError:
            return []
        found: dict[str, FoundHub] = {}

        class Listener:
            def add_service(self, zc, type_, name):
                info = zc.get_service_info(type_, name, 3000)
                if info and info.parsed_addresses():
                    host = info.parsed_addresses()[0]
                    found[host] = FoundHub(host, name.split(".")[0], host)

            def update_service(self, *a):
                pass

            def remove_service(self, *a):
                pass

        zc = Zeroconf()
        try:
            ServiceBrowser(zc, "_ihsp._tcp.local.", Listener())
            time.sleep(4)
        finally:
            zc.close()
        for hub in found.values():
            hub.paired = hub.host == self.host and bool(self.token)
        return list(found.values())

    async def pair(self, hub_id: str, progress: Callable[[str], None]) -> None:
        from dirigera.hub.auth import ALPHABET, CODE_LENGTH, get_token, random_code, send_challenge
        loop = asyncio.get_running_loop()
        verifier = random_code(ALPHABET, CODE_LENGTH)
        code = await loop.run_in_executor(None, send_challenge, hub_id, verifier)
        progress("press_button")
        end = time.monotonic() + PAIR_SECONDS
        while time.monotonic() < end:
            await asyncio.sleep(2)
            try:
                token = await loop.run_in_executor(None, get_token, hub_id, code, verifier)
            except Exception:  # noqa: BLE001 - not pressed yet
                continue
            self.storage.set("host", hub_id)
            self.storage.set("token", token)
            return
        raise BrandError("timeout", "the button on the hub wasn't pressed")

    async def unpair(self, hub_id: str) -> None:
        await self.stop()
        if self.storage:
            self.storage.delete("token")
            self.storage.delete("host")
        self.hub = None

    # ---- the hub ------------------------------------------------------------

    async def _in_thread(self, fn, *args):
        return await asyncio.get_running_loop().run_in_executor(None, fn, *args)

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        if not self.paired:
            return
        self.hub = self._factory(self.token, self.host)
        listen = getattr(self.hub, "create_event_listener", None)
        if listen:
            import threading
            threading.Thread(target=lambda: listen(on_message=self._on_message, reconnect=True),
                             name="dirigera-events", daemon=True).start()

    async def stop(self) -> None:
        stop = getattr(self.hub, "stop_event_listener", None)
        if stop:
            try:
                stop()
            except Exception:  # noqa: BLE001
                pass

    async def get_home(self) -> BrandHome:
        if self.hub is None:
            raise BrandError("unavailable", "not paired with a DIRIGERA hub")
        raw_devices = await self._in_thread(self.hub.get, "/devices")
        raw_scenes = await self._in_thread(self.hub.get, "/scenes")
        rooms: dict[str, Room] = {}
        devices = []
        for raw in raw_devices or []:
            if raw.get("isHidden"):
                continue
            dev = to_device(raw)
            if dev is None:
                continue
            devices.append(dev)
            r = raw.get("room") or {}
            if r.get("id"):
                rooms.setdefault(r["id"], Room(r["id"], r.get("name") or r["id"]))
        scenes = [Scene(s["id"], (s.get("info") or {}).get("name") or s["id"])
                  for s in raw_scenes or [] if s.get("type", "userScene") == "userScene"]
        self.devices = {d.id: d for d in devices}
        return BrandHome(list(rooms.values()), devices, scenes)

    async def set(self, changes, transition_ms=None):
        results = []
        for did, values in changes.items():
            dev = self.devices.get(did)
            if dev is None:
                results.append(Result(did, False, "unknown_device"))
                continue
            try:
                for body in patches(dev, values, transition_ms):
                    await self._in_thread(self.hub.patch, f"/devices/{did}", [body])
                results.append(Result(did))
            except Exception as e:  # noqa: BLE001
                LOG.error(f"dirigera: {did}: {e}")
                results.append(Result(did, False, "brand_error"))
        return results

    async def activate_scene(self, scene_id: str) -> Result:
        try:
            await self._in_thread(self.hub.post, f"/scenes/{scene_id}/trigger")
            return Result(scene_id)
        except Exception as e:  # noqa: BLE001
            LOG.error(f"dirigera: scene {scene_id}: {e}")
            return Result(scene_id, False, "brand_error")

    # ---- events (the hub's websocket, in its own thread) -----------------------

    def _on_message(self, ws, message) -> None:
        try:
            msg = json.loads(message) if isinstance(message, str) else message
        except ValueError:
            return
        self.handle(msg)

    def handle(self, msg: dict) -> None:
        kind, data = msg.get("type"), msg.get("data") or {}
        did = data.get("id")
        if kind in ("deviceAdded", "deviceRemoved", "sceneCreated", "sceneDeleted", "sceneUpdated"):
            self.home_changed()
            return
        if kind == "remotePressEvent" and did:
            action = PRESS.get(data.get("clickPattern", ""), "press")
            self.event("button.pressed", did, {"button": str(data.get("buttonIndex", "1")), "action": action})
            return
        if kind != "deviceStateChanged" or did not in self.devices:
            return
        dev = self.devices[did]
        attrs = data.get("attributes") or {}
        changed: dict[str, Any] = {}
        for src, (field, read) in CHANGES.items():
            if src in attrs and attrs[src] is not None:
                try:
                    changed[field] = read(attrs[src])
                except (TypeError, ValueError):
                    pass
        if "fanMode" in attrs:
            changed["on"] = attrs["fanMode"] != "off"
            if attrs["fanMode"] != "off":
                changed["mode"] = attrs["fanMode"]
        if "customName" in attrs or ("room" in data and (data["room"] or {}).get("id") != dev.room):
            self.home_changed()
        reachable = data.get("isReachable")
        before = dict(dev.state)
        dev.state.update(changed)
        if changed or reachable is not None:
            self.update(did, changed or None, reachable)
        if reachable is False and dev.available:
            dev.available = False
            self.event("device.unavailable", did)
        elif reachable is True and not dev.available:
            dev.available = True
            self.event("device.available", did)
        for field, (on_event, off_event) in EVENTS.items():
            if field in changed and before.get(field) != changed[field]:
                self.event(on_event if changed[field] else off_event, did)
        if "battery" in changed and changed["battery"] <= 10 < (before.get("battery") or 100):
            self.event("battery.low", did, {"battery": changed["battery"]})
