"""DIRIGERA as a brand: the hub's JSON, as dumped from real hubs, through the real manager."""
import json
import threading
import time

import pytest
from ovos_bus_client.message import Message

from ovos_home_plugin_dirigera import DirigeraBrand, patches, to_device
from ovos_phal_plugin_home import BrandStorage, HomePlugin

ROOM = {"id": "r-stue", "name": "Stue", "color": "ikea_green_no_65", "icon": "rooms_sofa"}
DEVICES = [
    {"id": "l1", "type": "light", "deviceType": "light", "isReachable": True, "isHidden": False, "room": ROOM,
     "attributes": {"customName": "Loftlampe", "isOn": True, "lightLevel": 80, "colorTemperature": 2700,
                    "colorTemperatureMin": 4000, "colorTemperatureMax": 2202, "colorMode": "temperature"},
     "capabilities": {"canSend": [], "canReceive": ["customName", "isOn", "lightLevel", "colorTemperature"]}},
    {"id": "l2", "type": "light", "deviceType": "light", "isReachable": True, "room": ROOM,
     "attributes": {"customName": "Lyskæde", "isOn": False, "lightLevel": 50, "colorHue": 120, "colorSaturation": 0.5},
     "capabilities": {"canReceive": ["isOn", "lightLevel", "colorHue", "colorSaturation"]}},
    {"id": "o1", "type": "outlet", "deviceType": "outlet", "isReachable": True, "room": {"id": "r-kok", "name": "Køkken"},
     "attributes": {"customName": "Kaffe", "isOn": False, "currentActivePower": 0.4, "totalEnergyConsumed": 12.25},
     "capabilities": {"canReceive": ["isOn"]}},
    {"id": "b1", "type": "blinds", "deviceType": "blinds", "isReachable": True, "room": ROOM,
     "attributes": {"customName": "Rullegardin", "blindsCurrentLevel": 0, "batteryPercentage": 77},
     "capabilities": {"canReceive": ["blindsTargetLevel"]}},
    {"id": "p1", "type": "airPurifier", "deviceType": "airPurifier", "isReachable": True, "room": ROOM,
     "attributes": {"customName": "STARKVIND", "fanMode": "auto", "currentPM25": 4},
     "capabilities": {"canReceive": ["fanMode"]}},
    {"id": "s1", "type": "sensor", "deviceType": "environmentSensor", "isReachable": True, "room": ROOM,
     "attributes": {"customName": "VINDSTYRKA", "currentTemperature": 21.5, "currentRH": 41, "currentPM25": 3, "vocIndex": 95}},
    {"id": "s2", "type": "sensor", "deviceType": "openCloseSensor", "isReachable": True, "room": {"id": "r-entre", "name": "Entré"},
     "attributes": {"customName": "Hoveddør", "isOpen": False, "batteryPercentage": 90}},
    {"id": "s3", "type": "sensor", "deviceType": "waterSensor", "isReachable": True, "room": {"id": "r-bad", "name": "Bad"},
     "attributes": {"customName": "BADRING", "waterLeakDetected": False, "batteryPercentage": 100}},
    {"id": "c1", "type": "controller", "deviceType": "controller", "isReachable": True, "room": ROOM,
     "attributes": {"customName": "STYRBAR", "batteryPercentage": 60}},
    {"id": "g1", "type": "gateway", "deviceType": "gateway", "attributes": {"customName": "DIRIGERA"}},
    {"id": "h1", "type": "light", "deviceType": "light", "isHidden": True, "attributes": {"customName": "Skjult", "isOn": False}},
]
SCENES = [{"id": "sc1", "type": "userScene", "info": {"name": "Godnat", "icon": "scenes_night"}},
          {"id": "sc2", "type": "wakeUpScene", "info": {"name": "Wake"}}]


class FakeHub:
    def __init__(self, token, host):
        assert (token, host) == ("tok", "192.168.1.50")
        self.patched, self.posted = [], []

    def get(self, route):
        return {"/devices": DEVICES, "/scenes": SCENES}[route]

    def patch(self, route, data):
        self.patched.append((route, data))
        return ""

    def post(self, route, data=None):
        self.posted.append(route)
        return {}


class Bus:
    def __init__(self):
        self.handlers, self.emitted, self.lock = {}, [], threading.Lock()

    def on(self, t, h):
        self.handlers.setdefault(t, []).append(h)

    def once(self, t, h):
        self.on(t, h)

    def remove(self, t, h):
        pass

    def emit(self, m):
        json.dumps(m.data)
        with self.lock:
            self.emitted.append(m)
        for h in list(self.handlers.get(m.msg_type, [])):
            h(m)

    def last(self, t):
        with self.lock:
            return next((m for m in reversed(self.emitted) if m.msg_type == t), None)


def ask(bus, t, data=None):
    bus.emit(Message(t, data or {}))
    return bus.last(t + ".response").data


@pytest.fixture
def home(tmp_path):
    bus = Bus()
    storage = BrandStorage(tmp_path, "dirigera")
    storage.set("host", "192.168.1.50")
    storage.set("token", "tok")
    brand = DirigeraBrand({}, storage, hub_factory=FakeHub)
    p = HomePlugin(bus=bus, config={"data_dir": str(tmp_path)}, brands={"dirigera": brand})
    end = time.time() + 3
    while p.status.get("dirigera") != "ok" and time.time() < end:
        time.sleep(0.02)
    yield bus, brand
    p.shutdown()


def test_devices_as_the_contract_wants_them():
    lamp = to_device(DEVICES[0])
    assert lamp.kind == "light" and lamp.capabilities["color_temp"] == {"min": 2202, "max": 4000}
    assert lamp.state == {"on": True, "brightness": 80, "color_temp": 2700}
    assert to_device(DEVICES[1]).state["color"] == {"h": 120, "s": 50}
    assert to_device(DEVICES[3]).state == {"position": 100, "battery": 77}, "IKEA level 0 is up: open"
    purifier = to_device(DEVICES[4])
    assert purifier.state == {"on": True, "mode": "auto", "pm25": 4}
    env = to_device(DEVICES[5])
    assert set(env.capabilities) == {"temperature", "humidity", "pm25", "voc"}
    assert to_device(DEVICES[9]) is None, "the hub itself is not a device"


def test_patches():
    lamp, blind, purifier = to_device(DEVICES[0]), to_device(DEVICES[3]), to_device(DEVICES[4])
    assert patches(lamp, {"on": True, "brightness": 30}, 400) == [
        {"attributes": {"isOn": True}}, {"attributes": {"lightLevel": 30}, "transitionTime": 400}]
    assert patches(lamp, {"on": False}, None) == [{"attributes": {"isOn": False}}]
    assert patches(blind, {"position": 0}, None) == [{"attributes": {"blindsTargetLevel": 100}}]
    assert patches(purifier, {"on": False}, None) == [{"attributes": {"fanMode": "off"}}]
    assert patches(purifier, {"mode": "high"}, None) == [{"attributes": {"fanMode": "high"}}]


def test_the_home_from_the_hub(home):
    bus, brand = home
    got = ask(bus, "ovos.home.get")
    assert {d["name"] for d in got["devices"]} == {"Loftlampe", "Lyskæde", "Kaffe", "Rullegardin", "STARKVIND",
                                                   "VINDSTYRKA", "Hoveddør", "BADRING", "STYRBAR"}
    assert [s["name"] for s in got["scenes"]] == ["Godnat"]
    assert {r["name"] for r in got["rooms"]} == {"Stue", "Køkken", "Entré", "Bad"}
    assert got["brands"][0]["hosts"] == ["192.168.1.50"]


def test_set_and_scene(home):
    bus, brand = home
    r = ask(bus, "ovos.home.set", {"target": {"rooms": ["home:stue"], "kind": "light"}, "set": {"on": False}})
    assert r["ok"]
    assert sorted(x[0] for x in brand.hub.patched) == ["/devices/l1", "/devices/l2"]
    assert ask(bus, "ovos.home.scene.activate", {"id": "dirigera:sc1"})["ok"]
    assert brand.hub.posted == ["/scenes/sc1/trigger"]


def test_events_from_the_websocket(home):
    bus, brand = home
    brand.handle({"type": "deviceStateChanged", "data": {"id": "s3", "attributes": {"waterLeakDetected": True}}})
    ev = bus.last("ovos.home.event").data
    assert (ev["type"], ev["announce"], ev["room"]) == ("leak.detected", True, "home:bad")
    brand.handle({"type": "deviceStateChanged", "data": {"id": "l1", "attributes": {"lightLevel": 20}}})
    assert ask(bus, "ovos.home.device.get", {"id": "dirigera:l1"})["device"]["state"]["brightness"] == 20
    brand.handle({"type": "remotePressEvent", "data": {"id": "c1", "clickPattern": "doublePress"}})
    assert bus.last("ovos.home.event").data["data"]["action"] == "double"
    brand.handle({"type": "deviceStateChanged", "data": {"id": "s2", "isReachable": False}})
    assert bus.last("ovos.home.event").data["type"] == "device.unavailable"


def test_not_paired_says_so(tmp_path):
    bus = Bus()
    brand = DirigeraBrand({}, BrandStorage(tmp_path, "dirigera"), hub_factory=FakeHub)
    p = HomePlugin(bus=bus, config={"data_dir": str(tmp_path)}, brands={"dirigera": brand})
    time.sleep(0.3)
    assert p.status["dirigera"] == "not_paired"
    row = ask(bus, "ovos.home.panel.brands")["items"][0]
    assert row["can_pair"] and not row["can_unpair"]
    p.shutdown()


def test_pairing_waits_for_the_button(tmp_path, monkeypatch):
    import dirigera.hub.auth as auth
    pressed = {"n": 0}
    monkeypatch.setattr(auth, "send_challenge", lambda host, verifier: "code")

    def token(host, code, verifier):
        pressed["n"] += 1
        if pressed["n"] < 2:
            raise RuntimeError("not yet")
        return "tok"
    monkeypatch.setattr(auth, "get_token", token)
    import ovos_home_plugin_dirigera as m
    real_sleep = m.asyncio.sleep
    monkeypatch.setattr(m.asyncio, "sleep", lambda s: real_sleep(0))
    bus = Bus()
    brand = DirigeraBrand({}, BrandStorage(tmp_path, "dirigera"), hub_factory=FakeHub)
    p = HomePlugin(bus=bus, config={"data_dir": str(tmp_path)}, brands={"dirigera": brand})
    assert ask(bus, "ovos.home.brand.pair", {"brand": "dirigera", "hub": "192.168.1.50"})["ok"]
    end = time.time() + 3
    while p.status.get("dirigera") != "ok" and time.time() < end:
        time.sleep(0.02)
    statuses = [m.data["status"] for m in bus.emitted if m.msg_type == "ovos.home.brand.pair.status"]
    assert statuses == ["press_button", "paired"] and p.status["dirigera"] == "ok"
    p.shutdown()
