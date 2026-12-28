import json
import struct
import urllib.error
import urllib.request
import threading
import time

import pytest

from apexctl import audio, device, effects, engine, gamesense, inputs, keys, notify, oled, onboard, sensors, sim, sysinfo, protocol as P
from apexctl.__main__ import main
from apexctl.config import DEFAULT, Store, clean


@pytest.fixture(autouse=True)
def dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "c"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "r"))


ALL = keys.ANALOG_KEYS


# Octets de référence : trames de SteelSeries GG relevées sur un vrai 1038:1628
# (steelseriesgg-rs, docs/development/apex-pro-tkl-2023-gg-capture.md).
def test_frames_match_gg_captures():
    r = P.actuation(dict.fromkeys(ALL, 1))
    assert r.feature and len(r.data) == 645
    assert r.data[:11].hex(" ") == "00 38 61 44 00 04 05 05 05 05 05"
    assert P.actuation(dict.fromkeys(ALL, 40)).data[:6].hex(" ") == "00 38 61 44 00 04"
    assert P.release_mode(dict.fromkeys(ALL, 2)).data[:6].hex(" ") == "00 38 62 44 04 02"
    assert P.release_mode({**dict.fromkeys(ALL, 0), 0x1A: 2}).data.count(b"\x1a\x02") == 1
    for on, want in ((True, "00 38 66 01"), (False, "00 38 66 00")):
        r = P.rapid_tap_enable(on)
        assert not r.feature and len(r.data) == 65 and r.data[:4].hex(" ") == want
    assert P.rapid_tap_pairs([(4, 7, 3)]).data[:9].hex(" ") == "00 38 67 0a 00 04 07 03 00"
    r = P.lighting(dict.fromkeys(keys.LIGHT_KEYS, (1, 2, 3)))
    assert r.feature and len(r.data) == 645 and r.data[1] == 0x40 and r.data[2] == 86
    assert r.data[3:11].hex(" ") == "04 01 02 03 05 01 02 03"
    assert P.lighting_release() == (False, b"\0\x41".ljust(65, b"\0"))
    assert P.oled(b"\xff" * 640).data[:4].hex(" ") == "00 1f 81 ff" and P.oled(bytes(640)).feature
    assert P.oled_release().data[:3].hex(" ") == "00 1f 82"


@pytest.mark.parametrize("mm,h,l", [(1, 0x05, 0x05), (10, 0x15, 0x12), (18, 0x2F, 0x2A), (20, 0x39, 0x34),
                                    (30, 0x86, 0x7B)])
def test_actuation_scale_matches_blob_values(mm, h, l):
    assert P.ACTUATION[mm - 1] == (h, l)


def test_key_tables():
    gg = keys.GG_LIGHT_KEYS
    assert len(gg) == len(set(gg)) == 0x54 and len(ALL) == len(set(ALL)) == 0x44
    assert len(P.ACTUATION) == 40
    for name, (_, layout, labels) in keys.LAYOUTS.items():
        hids = [k.hid for k in layout]
        assert len(hids) == len(set(hids)) == (85 if "us" not in name else 84), name
        assert set(hids) <= set(keys.LIGHT_KEYS) and set(hids) <= set(labels)


def test_settings_never_touch_flash():
    built = [P.lighting({}), P.lighting_release(), P.oled(bytes(640)), P.oled_release(), P.firmware_query(),
             P.sensor_query(ALL[:14]), P.key_mappings({}), P.key_mappings({}, P.DEEP), P.second_actuation({}),
             *engine.analog_reports({**DEFAULT["analog"], "rapid_tap": True})]
    assert {r.data[1] for r in built} == {0x40, 0x41, 0x1F, 0x90, 0x38, 0x36, 0xF3}


def test_bad_values_are_refused():
    for bad in ({4: 10}, dict.fromkeys(ALL, 0), dict.fromkeys(ALL, 41)):
        with pytest.raises(ValueError):
            P.actuation(bad)
    for pairs in ([(4, 4, 0)], [(4, 7, 0), (7, 8, 0)], [(0x29, 4, 0)], [(4, 7, 4)]):
        with pytest.raises(ValueError):
            P.rapid_tap_pairs(pairs)


def test_firmware_reply():
    raw = b"\x90\x001.19.7".ljust(64, b"\0")
    assert P.parse_firmware(raw) == P.parse_firmware(b"\0" + raw) == "1.19.7"
    assert P.parse_firmware(b"\x0f\x05\x05") is None and P.parse_firmware(b"") is None


def node(root, name, pid, descriptor):
    d = root / name / "device"
    d.mkdir(parents=True)
    (d / "uevent").write_text(f"DRIVER=hid-generic\nHID_ID=0003:00001038:0000{pid:04X}\n")
    (d / "report_descriptor").write_bytes(descriptor)


def test_find_picks_vendor_interface(tmp_path):
    node(tmp_path, "hidraw0", 0x1628, b"\x05\x01\x09\x06")
    node(tmp_path, "hidraw1", 0x1628, b"\x06\xc0\xff\x09\x01")
    assert device.find(tmp_path) == ("hidraw1", P.TKL_2023)


def test_find_refuses_cousins(tmp_path):
    node(tmp_path, "hidraw0", 0x1632, b"\x06\xc0\xff\x09\x01")
    with pytest.raises(device.NotFound, match="Wireless"):
        device.find(tmp_path)


def test_hidraw_ioctl_number():
    assert device._hidioc(6, 645) == 0xC2854806 and device._hidioc(7, 645) == 0xC2854807  # _IOC(_IOC_READ|_IOC_WRITE, 'H', 6, 645)


@pytest.mark.parametrize("raw", [{}, {"lighting": 3, "analog": [], "oled": None},
                                 {"analog": {"keys": {"4": {"act": 999}, "x": 1, "41": {}}, "pairs": [[4, 4, 0], 7]}}])
def test_clean_survives_garbage(raw):
    c = clean(raw)
    engine.analog_reports(c["analog"])
    effects.frame(c["lighting"], keys.positions("azerty"), 1.0)
    assert not c["analog"]["managed"]


def test_effects_in_range():
    pos = keys.positions("azerty")
    for e in effects.ANIMATED + ("static", "gradient", "off"):
        for t in (0, 0.3, 7.7, 1e6):
            f = effects.frame({**DEFAULT["lighting"], "effect": e}, pos, t)
            assert set(f) == set(keys.LIGHT_KEYS)
            assert all(0 <= c <= 255 for rgb in f.values() for c in rgb)


def test_oled_bit_order():
    im, _ = oled.blank()
    im.putpixel((0, 0), 1)
    im.putpixel((127, 39), 1)
    b = oled.pack(im)
    assert len(b) == 640 and b[0] == 0x80 and b[-1] == 0x01


class Board:
    """Clavier simulé + raccourcis pour les tests."""
    def __init__(self, model=P.TKL_2023):
        self.port = sim.SimPort(model)
        self.kb = device.Keyboard(self.port, model)

    @property
    def sent(self):
        return [r for r in self.port.log if r.data[1] not in (0x90, 0xB6)]

    @property
    def adc(self):
        return self.port.adc

    def cmds(self):
        return [r.data[1:3].hex() for r in self.sent]


def wait(cond, timeout=4.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class FakeUinput:
    def __init__(self):
        self.keys = []

    def key(self, code, down):
        self.keys.append((code, down))

    def close(self):
        pass


@pytest.fixture
def running(request):
    boards, model = [], getattr(request, "param", P.TKL_2023)

    def opener():
        boards.append(Board(model))
        return boards[-1].kb
    store = Store()
    e = engine.Engine(store, open_keyboard=opener, player=inputs.Player(FakeUinput))
    t = threading.Thread(target=e.run)
    t.start()
    assert wait(lambda: boards and engine.read_status().get("connected"))
    yield store, e, t, boards
    e.stop()
    t.join(5)
    assert not t.is_alive()


def edit(store, **sections):
    p = store.load()
    for s, v in sections.items():
        p[s].update(v)
    store.save(p)


def test_engine_sends_nothing_by_default(running):
    time.sleep(0.4)
    assert running[3][0].sent == []


def test_engine_applies_only_what_changed(running):
    store, _, _, (kb,) = running
    edit(store, lighting={"effect": "static", "base": "#ff0000"})
    assert wait(lambda: kb.cmds() == ["4056"])
    assert kb.sent[0].data[3:7] == b"\x04\xff\0\0"
    edit(store, analog={"managed": True})
    assert wait(lambda: kb.cmds()[1:] == ["3861", "3865", "3862", "3866"])
    edit(store, oled={"mode": "text", "text": "é"})
    assert wait(lambda: kb.cmds()[5:] == ["1f81"])
    edit(store, lighting={"effect": "onboard"}, oled={"mode": "off"})
    assert wait(lambda: kb.cmds()[6:] == ["4100", "1f82"])


def test_engine_reapplies_after_replug(running):
    store, _, _, boards = running
    edit(store, lighting={"effect": "static"}, analog={"managed": True})
    assert wait(lambda: len(boards[0].sent) == 5)
    boards[0].port.unplugged = True
    edit(store, lighting={"base": "#00ff00"})
    assert wait(lambda: len(boards) == 2 and len(boards[1].sent) == 5) and boards[0].port.closed


def test_engine_animates_then_releases(running):
    store, e, t, (kb,) = running
    edit(store, lighting={"effect": "wave"}, oled={"mode": "monitor"})
    time.sleep(2)
    n = kb.cmds().count("4056")
    assert 35 <= n <= 60, n
    assert "1f81" in kb.cmds()
    e.stop()
    t.join(5)
    assert kb.cmds()[-2:] == ["1f82", "4100"] and engine.read_status() == {}


def test_second_engine_waits(running):
    store, first, t, _ = running
    opened = []
    second = engine.Engine(store, role="fenêtre", open_keyboard=lambda: opened.append(Board()) or opened[-1].kb)
    t2 = threading.Thread(target=second.run)
    t2.start()
    time.sleep(0.7)
    assert not opened
    first.stop()
    assert wait(lambda: opened)
    second.stop()
    t2.join(5)


def test_cli(capsys):
    assert main(["rgb", "static", "--color", "00ff88", "--brightness", "40"]) == 0
    assert Store().load()["lighting"]["base"] == "#00ff88"
    assert main(["actuation", "1.0", "--dry-run"]) == 0
    assert "00 38 61 44 00 04 15 12" in capsys.readouterr().out
    assert not Store().load()["analog"]["managed"]
    assert main(["actuation", "0,4"]) == 0
    assert Store().load()["analog"]["default"]["act"] == 4
    for bad in (["actuation", "5"], ["rgb", "static", "--color", "zz"], ["profile", "nope"], ["oled", "image", "/x"]):
        with pytest.raises(SystemExit):
            main(bad)
    assert main(["status"]) == 1


def test_store_rejects_paths():
    for name in ("../x", "a/b", "", ".cache"):
        with pytest.raises(ValueError):
            Store().path(name)
    (Store().profiles_dir).mkdir(parents=True)
    Store().path("Jeu").write_text("{cassé")
    assert Store().load("Jeu") == json.loads(json.dumps(clean({})))


# Réponses relevées sur un vrai 1628 (apex-analog-mapper, issue 21) : Z enfoncée à moitié puis à fond.
HALF = "00F300500E2B48011453011A7A07083601155B01174D011C47011822010C3D011251011325012F2F01305701311400"
DOWN = "00F300500E2B4901144E011AEA0E083A01155901174A011C47011825010C3C011251011322012F3101305201311400"
GROUP2 = (0x2B, 0x14, 0x1A, 0x08, 0x15, 0x17, 0x1C, 0x18, 0x0C, 0x12, 0x13, 0x2F, 0x30, 0x31)


def test_sensor_captures():
    q = P.sensor_query(GROUP2)
    assert not q.feature and q.data[:11].hex(" ") == "00 f3 50 0e 2b 00 00 14 00 00 1a"
    s = sensors.Sensors()
    s.feed({0x1A: 394, 0x14: 345})
    seen = []
    for text, raw in ((HALF, 1914), (DOWN, 3818)):
        v = P.parse_sensors(bytes.fromhex(text).ljust(65, b"\0"), GROUP2)
        assert v[0x1A] == raw and P.parse_sensors(bytes.fromhex(text)[1:], GROUP2) == v
        s.feed(v)
        seen.append(s.depth[0x1A])
        assert s.depth[0x14] == 0
    assert 18 <= seen[0] <= 30 and seen[1] == 40, seen
    assert P.parse_sensors(b"\x38\x00\x66".ljust(64, b"\0"), GROUP2) is None


def test_depth_scale_is_monotonic_and_matches_thresholds():
    vals = [sensors.to_tenths(x / 2) for x in range(460)]
    assert vals == sorted(vals) and vals[0] == 0 and vals[-1] == 40
    for mm in (10, 18, 20, 30):
        assert sensors.to_tenths(P.ACTUATION[mm - 1][0]) == pytest.approx(mm)


def test_mapping_frames():
    assert len(keys.MAPPING_KEYS) == len(set(keys.MAPPING_KEYS)) == 91
    r = P.key_mappings({0x39: (0x51, 0x29)})
    assert r.feature and r.data[:10].hex(" ") == "00 36 00 5b 04 51 04 00 00 00"
    assert bytes((0x39, 0x51, 0x29, 0, 0, 0)) in r.data
    r = P.second_actuation({0x1A: 20})
    assert r.data[:5].hex(" ") == "00 38 61 44 02" and b"\x1a\x39\x34" in r.data and b"\x04\0\0\x05" in r.data
    with pytest.raises(ValueError):
        P.key_mappings({0x39: (0x71, 0)})
    base = {h: (0x62, 1, 0, 0, 0) for h in keys.MAPPING_KEYS}
    assert bytes((0x05, 0x62, 1, 0, 0, 0)) in P.key_mappings({4: (0x51, 5)}, P.FN, base).data


def test_fn_and_bad_actions_are_dropped():
    k = {"240": {"tap": [0x51, 4]}, "57": {"tap": [0x51, 0x29], "deep": [9, 9]}, "58": {"deep": [0x51, 4]}}
    assert list(clean({"remap": {"managed": True, "keys": k}})["remap"]["keys"]) == ["57"]


def test_engine_remaps_and_restores(running):
    store, _, _, (kb,) = running
    edit(store, remap={"managed": True, "keys": {"57": {"tap": [0x51, 0x29]}}})
    assert wait(lambda: kb.cmds() == ["3600"])
    edit(store, remap={"keys": {"57": {"tap": [0x51, 0x29]}, "26": {"deep": [0x51, 0xE1], "deep_at": 35}}})
    assert wait(lambda: kb.cmds()[1:] == ["3600", "3602", "3861"])
    assert kb.port.maps[P.BASE][0x39][:2] == (0x51, 0x29) and kb.port.ram["deep"][0x1A] == P.ACTUATION[34]
    store.save(clean({}), "Vierge")
    store.set_state(profile="Vierge")
    assert wait(lambda: len(kb.sent) == 7) and kb.port.maps[P.BASE][0x39][:2] == (0x51, 0x39)
    assert not engine.read_status()["warning"]


def test_live_pressure_only_on_request(running):
    _, _, _, (kb,) = running
    live = sensors.Live()
    time.sleep(0.3)
    assert not live.data.exists()
    live.request()
    assert wait(lambda: live.read())
    assert live.data.stat().st_mode & 0o777 == 0o600
    kb.adc[0x1A] = 3818
    assert wait(lambda: live.read()[0x1A] == 40)
    kb.adc[0x1A] = 394
    assert wait(lambda: live.read()[0x1A] == 0)
    kb.port.adc = None
    assert wait(lambda: engine.read_status().get("sensors") is False)
    live.cancel()
    assert wait(lambda: not live.data.exists())


def test_reactive_lighting(running):
    store, _, _, (kb,) = running
    edit(store, lighting={"effect": "pressure", "base": "#ffffff"})
    assert wait(lambda: kb.sent and kb.sent[-1].data[4] == 26)
    kb.adc[0x04] = 3900
    assert wait(lambda: kb.sent[-1].data[3:5] == b"\x04\xff")


def test_profile_follows_program(running, monkeypatch):
    store = running[0]
    now = []
    monkeypatch.setattr(engine, "running", lambda names: next((n for n in names if n in now), None))
    store.save(clean({}), "FPS")
    store.set_state(rules=[["cs2", "FPS"], ["x", "absent"]])
    assert wait(lambda: engine.read_status().get("profile") == "Défaut")
    now.append("cs2")
    assert wait(lambda: engine.read_status().get("profile") == "FPS")
    now.clear()
    assert wait(lambda: engine.read_status().get("profile") == "Défaut")


def test_running_finds_this_python():
    import sys
    from pathlib import Path
    me = Path(sys.argv[0] if sys.argv[0].endswith("pytest") else sys.executable).name
    comm = Path("/proc/self/comm").read_text().strip()
    assert sysinfo.running(["rien-de-tel", me]) or sysinfo.running([comm])
    assert sysinfo.running(["rien-de-tel"]) is None


# --- couche Fn, configurations internes ---------------------------------------------------------------

def test_fn_layer_keeps_factory_shortcuts(running):
    store, _, _, (kb,) = running
    edit(store, remap={"managed": True, "keys": {"4": {"fn": [0x61, 0xE9]}}})
    assert wait(lambda: kb.port.maps[P.FN][4][:2] == (0x61, 0xE9))
    assert kb.port.maps[P.FN][0x45][:2] == (0x62, 4)  # Fn + F12 d'origine
    edit(store, remap={"managed": True, "keys": {}})
    store.save(clean({"remap": {"managed": True, "keys": {}}}))
    assert wait(lambda: kb.port.maps[P.FN][4] == (0, 0, 0, 0, 0))


def test_readback_reports_a_lying_keyboard(running):
    store, _, _, (kb,) = running
    original = kb.port.set_feature
    kb.port.set_feature = lambda d: None if d[1] == 0x36 else original(d)
    edit(store, remap={"managed": True, "keys": {"57": {"tap": [0x51, 0x29]}}})
    assert wait(lambda: "affectations" in engine.read_status().get("warning", ""))


def test_checksum_vector_and_slot_format():
    assert onboard.checksum((0x12345678).to_bytes(4, "little")) == 0xDF8A8A2B  # vecteur de référence STM32
    b = sim.stock_slot("main")
    assert onboard.valid(b) and onboard.name(b) == "main" and not onboard.valid(b[:-1])
    broken = bytearray(b)
    broken[1100] ^= 1
    assert not onboard.valid(bytes(broken))
    # emplacements relevés dans les captures : W = 16, donc 1100, 1170, 1462
    assert onboard.ORDER[16] == 0x1A and (onboard.ACT_H + 16, onboard.ACT_L + 16, onboard.MODE + 16) == (1100, 1170, 1462)
    assert len(onboard.ORDER) == 100 and set(onboard.ORDER[:70]) - {0} == set(ALL)


def ask(op, **args):
    r = engine.Request(op, **args)
    assert wait(lambda: r.answer(), 15)
    return r.answer()


def test_slots_list_save_activate_restore(running):
    store, _, _, (kb,) = running
    assert ask("slots")["names"] == ["main", "Config 2", "Config 3", "Config 4", "Config 5"]
    store.save(clean({"analog": {"managed": True, "default": {"act": 4, "mode": 2, "sens": 3}},
                      "remap": {"managed": True, "keys": {"57": {"tap": [0x51, 0x29]}, "26": {"deep": [0x51, 0xE1]}}},
                      "oled": {"mode": "text", "text": "Azog"}}), "Jeu")
    before = kb.port.slots[2]
    assert "relue" in ask("save", slot=2, profile="Jeu")["done"]
    new = kb.port.slots[2]
    assert onboard.valid(new) and onboard.name(new) == "Jeu" and [i for i in range(5) if i != 2 and kb.port.slots[i] != sim.stock_slot(
        ["main", "Config 2", "", "Config 4", "Config 5"][i])] == []
    assert new[12304:12320] == before[12304:12320] and any(new[onboard.OLED:onboard.OLED + 640])
    ask("activate", slot=2)
    assert kb.port.active == 2 and kb.port.ram["act"][4] == P.ACTUATION[3] and kb.port.maps[P.BASE][0x39][1] == 0x29
    assert kb.port.maps[P.DEEP][0x1A][:2] == (0x51, 0xE1) and kb.port.maps[P.FN][0x45][:2] == (0x62, 4)
    n = len(kb.sent)
    store.set_state(profile="Jeu")
    time.sleep(0.4)
    assert len(kb.sent) == n and engine.read_status()["paused"]  # en pause, rien n'est envoyé
    backups = ask("slots")["backups"]
    assert len(backups) == 1
    ask("restore", slot=2, file=backups[0])
    assert kb.port.slots[2] == before
    store.set_state(paused=False)
    assert wait(lambda: len(kb.sent) > n + 28)


def test_save_refuses_unknown_format_and_bad_path(running):
    store, _, _, (kb,) = running
    kb.port.slots[1] = b"\xff" * P.SLOT_LEN
    assert "rien n'a" in ask("save", slot=1, profile="Défaut")["error"]
    assert "error" in ask("restore", slot=1, file="../../state.json") and "error" in ask("save", slot=9, profile="x")
    assert not [c for c in kb.cmds() if c.startswith("02")]


# --- frappe, macros, couches lumineuses ------------------------------------------------------------------

def event(code, value):
    return inputs.EVENT.pack(0, 0, 1, code, value)


def test_evdev_table():
    assert inputs.EVENT.size == 24 and len(set(keys.EVDEV) & set(keys.LIGHT_KEYS)) == 85
    got = []
    inputs.Watcher(lambda h, d: got.append((h, d))).feed(event(17, 1) + event(17, 2) + event(17, 0) + event(183, 1))
    assert got == [(0x1A, True), (0x1A, False), (0x68, True)]


def test_macro_runs_from_its_signal_key(running):
    store, e, _, (kb,) = running
    store.save(clean({"macros": {"combo": {"steps": [[30, 1, 0], [30, 0, 5], [48, 1, 0]], "repeat": "once"}},
                      "remap": {"managed": True, "keys": {"58": {"tap": ["m", "combo"]}}}}))
    assert wait(lambda: kb.port.maps[P.BASE][0x3A][:2] == (0x51, 0x68))
    e.watcher.feed(event(183, 1) + event(183, 0))
    assert wait(lambda: e.player._out and len(e.player._out.keys) == 4)
    assert e.player._out.keys == [(30, True), (30, False), (48, True), (48, False)]  # touche oubliée relâchée


def test_macro_repeat_modes_and_command(tmp_path):
    p = inputs.Player(FakeUinput)
    m = {"kind": "keys", "steps": [[30, 1, 0], [30, 0, 1]], "repeat": "hold", "command": ""}
    p.press("x", m)
    time.sleep(0.15)
    p.release("x", m)
    assert wait(lambda: not p._runs)
    n = len(p._out.keys)
    assert n >= 6 and n % 2 == 0
    p.press("y", {**m, "repeat": "toggle"})
    time.sleep(0.05)
    p.press("y", {**m, "repeat": "toggle"})
    assert wait(lambda: not p._runs)
    f = tmp_path / "fait"
    p.press("z", {**m, "kind": "command", "command": f"touch '{f}'"})
    assert wait(f.exists)
    p.press("z", {**m, "kind": "command", "command": "programme-inexistant"})
    assert "inexistant" in p.error


def test_macro_signals_avoid_used_keys():
    macros = {f"m{i}": {} for i in range(14)}
    entries = {str(h): {"tap": ["m", f"m{i}"]} for i, h in enumerate(range(4, 18))}
    c = clean({"macros": macros, "remap": {"keys": {**entries, "57": {"tap": [0x51, 0x68]}}}})
    layers, _, signals = engine.resolve(c["remap"])
    assert len(signals) == 11 and 0x68 not in signals and layers[0][0x39] == (0x51, 0x68)


def test_reactive_layer_and_idle(running):
    store, e, _, (kb,) = running
    edit(store, lighting={"effect": "static", "base": "#000000", "reactive": {"effect": "flash", "color": "#ffffff"}})
    assert wait(lambda: kb.port.leds is not None)
    kb.adc[0x1A] = 3000
    assert wait(lambda: kb.port.leds[0x1A][0] > 100) and kb.port.leds[0x04] == (0, 0, 0)
    kb.adc[0x1A] = 394
    assert wait(lambda: kb.port.leds[0x1A] == (0, 0, 0))
    edit(store, lighting={"base": "#00ff00", "idle": {"after": 1, "effect": "off", "color": "#ffffff"}})
    assert wait(lambda: kb.port.leds[4] == (0, 255, 0))
    e._typed_at -= 61
    assert wait(lambda: kb.port.leds[4] == (0, 0, 0))
    kb.adc[0x1A] = 3000
    assert wait(lambda: kb.port.leds[4] == (0, 255, 0))


def test_audio_levels_find_the_note():
    import math
    quiet = audio.levels([0] * 512)
    low = audio.levels([int(20000 * math.sin(2 * math.pi * 100 * i / audio.RATE)) for i in range(512)])
    high = audio.levels([int(20000 * math.sin(2 * math.pi * 6000 * i / audio.RATE)) for i in range(512)])
    assert max(quiet) == 0 and low.index(max(low)) < 5 and high.index(max(high)) > 11


def post(path, body, **headers):
    req = urllib.request.Request(f"http://127.0.0.1:{gamesense.PORT}{path}", json.dumps(body).encode(), headers)
    return urllib.request.urlopen(req, timeout=3).status


def test_gamesense_event_reaches_the_board(running):
    store, _, _, (kb,) = running
    store.set_state(gamesense=True)
    assert wait(lambda: _up())
    post("/game_metadata", {"game": "TEST", "game_display_name": "Test", "deinitialize_timer_length_ms": 1000})
    red, green = ({"red": r, "green": g, "blue": 0} for r, g in ((255, 0), (0, 255)))
    post("/bind_game_event", {"game": "TEST", "event": "HEALTH", "min_value": 0, "max_value": 100, "handlers": [
        {"device-type": "rgb-per-key-zones", "zone": "function-keys", "mode": "percent",
         "color": {"gradient": {"zero": red, "hundred": green}}},
        {"device-type": "screened", "mode": "screen", "datas": [{"has-text": True, "prefix": "PV "}]}]})
    post("/game_event", {"game": "TEST", "event": "HEALTH", "data": {"value": 50}})
    assert wait(lambda: kb.port.leds and kb.port.leds[0x3A] == (128, 128, 0) and kb.port.leds[0x45] == (0, 0, 0))
    assert wait(lambda: kb.port.screen == oled.pack(oled.text("PV 50")))
    with pytest.raises(urllib.error.HTTPError):
        post("/game_event", {"game": "TEST", "event": "HEALTH"}, Origin="https://exemple.fr")
    assert wait(lambda: kb.port.leds is None and kb.port.screen is None)  # le jeu s'est tu


def _up():
    try:
        return post("/game_heartbeat", {"game": "TEST"}) == 200
    except OSError:
        return False


def test_gamesense_link(tmp_path):
    pfx = tmp_path / ".local/share/Steam/steamapps/compatdata/105600/pfx"
    pfx.mkdir(parents=True)
    (path,) = [gamesense.link(p) for p in gamesense.steam_prefixes(tmp_path)]
    assert json.loads(path.read_text()) == {"address": f"127.0.0.1:{gamesense.PORT}"}


@pytest.mark.parametrize("model", P.MODELS.values(), ids=lambda m: m.name)
def test_automatic_check_leaves_no_trace(monkeypatch, tmp_path, capsys, model):
    from apexctl import __main__ as cli
    port = sim.SimPort(model)
    before = {k: dict(v) for k, v in port.maps.items()}
    monkeypatch.setattr(cli, "Keyboard", lambda: device.Keyboard(port, model))
    monkeypatch.setenv("HOME", str(tmp_path))
    assert main(["test", "--auto"]) == 0, capsys.readouterr().out
    assert port.maps == before and port.leds is None and port.screen is None
    assert "ÉCHEC" not in (tmp_path / "apexctl-rapport.txt").read_text()
    assert not {r.data[1] for r in port.log} & {0x02, 0x03, 0xB1}
    assert struct.calcsize("llHHi") == 24


def test_3d_model_is_closed_and_faces_out():
    pytest.importorskip("PySide6")
    from apexctl import scene
    for name, n in (("azerty", 85), ("qwerty-us", 84)):
        data, order = scene.build(name)
        assert len(order) == len(set(order)) == n
        v = struct.unpack(f"{len(data) // 4}f", data)
        rows = [v[i:i + 10] for i in range(0, len(v), 10)]
        assert len(rows) % 3 == 0
        for x, y, z, nx, ny, nz, *_, key, mat in rows:
            assert abs(nx * nx + ny * ny + nz * nz - 1) < 1e-3 and -1 <= key < n and mat in range(5)
            assert mat == scene.FLOOR or (abs(x) < 9.7 and abs(z) < 3.7 and -1 < y < 1)


# --- Apex Pro TKL Gen 3 (1642) ------------------------------------------------------------------------------

def test_gen3_is_found_with_its_own_table(tmp_path):
    node(tmp_path, "hidraw0", 0x1642, b"\x06\xc0\xff\x09\x01")
    node(tmp_path, "hidraw1", 0x1642, b"\x06\xc1\xff\x09\x01")
    assert device.find(tmp_path) == ("hidraw0", P.TKL_GEN3)
    t = P.TKL_GEN3.table
    assert len(t) == 40 and t[9] == (17, 15) and t[17] == (40, 37) and t[39] == (219, 213)  # relevé de GG sur un 1642
    assert P.actuation(dict.fromkeys(ALL, 10), t).data[:8].hex(" ") == "00 38 61 44 00 04 11 0f"
    assert sensors.to_tenths(40, t) == pytest.approx(18) and sensors.to_tenths(219, t) == 40


def test_gen3_screen_is_packed_by_columns():
    im, _ = oled.blank()
    for xy in ((0, 0), (5, 9), (127, 39)):
        im.putpixel(xy, 1)
    out = P.by_columns(oled.pack(im))
    assert {i: b for i, b in enumerate(out) if b} == {0: 1, 128 + 5: 2, 4 * 128 + 127: 0x80}


@pytest.mark.parametrize("running", [P.TKL_GEN3], indirect=True)
def test_gen3_end_to_end(running):
    store, _, _, (kb,) = running
    store.save(clean({"lighting": {"effect": "static", "base": "#ff0000"}, "oled": {"mode": "text", "text": "Azog"},
                      "analog": {"managed": True, "default": {"act": 10}},
                      "remap": {"managed": True, "keys": {"57": {"tap": [0x51, 0x29]}}}}))
    assert wait(lambda: kb.port.leds and kb.port.leds.get(0xFB) == (255, 0, 0) and len(kb.port.leds) == 87)
    assert wait(lambda: kb.port.screen == oled.pack(oled.text("Azog")))
    assert kb.port.ram["act"][4] == (17, 15) and kb.port.maps[P.BASE][0x39][1] == 0x29
    assert ask("slots")["names"][0] == "main"
    for op, more in (("save", {"profile": "Défaut"}), ("restore", {"file": "x.bin"})):
        assert "apexctl memoire" in ask(op, slot=1, **more)["error"]
    assert not {r.data[1] for r in kb.sent} & {0x02, 0x03, 0xB1}


def test_older_slot_format_is_recognised_but_never_written():
    short = bytearray(sim.stock_slot("Config 1"))
    short[onboard.DEVICE_SCHEMA] = 6
    at = 11000
    short[at:at + 4] = onboard.checksum(bytes(short[:at])).to_bytes(4, "little")
    short[at + 4:] = b"\xff" * (P.SLOT_LEN - at - 4)
    blob = bytes(short)
    assert onboard.find_checksum(blob) == at and not onboard.valid(blob) and onboard.name(blob) == "Config 1"
    assert onboard.find_checksum(sim.stock_slot("main")) == onboard.CRC
    broken = bytearray(blob)
    broken[500] ^= 1
    assert onboard.find_checksum(bytes(broken)) is None
    with pytest.raises(ValueError):
        onboard.build(blob, "x", None, None, {}, None, None)


def test_gen3_travel_from_a_real_board():
    s = sensors.Sensors(P.TKL_GEN3)
    s.feed({0x1A: 267})
    s.feed({0x1A: 2946})
    assert s.depth[0x1A] == 40
    s.feed({0x1A: 267})
    assert s.depth[0x1A] == 0


# --- éclairage avancé ------------------------------------------------------------------------------------

def test_gradient_wraps_without_a_seam():
    stops = [(0, (255, 0, 255)), (33, (255, 255, 0)), (66, (0, 200, 255))]
    assert effects.sample(stops, 0) == (255, 0, 255) and effects.sample(stops, 0.33) == (255, 255, 0)
    a, b = effects.sample(stops, 0.9999), effects.sample(stops, 0.0001)
    assert max(abs(x - y) for x, y in zip(a, b)) < 1
    assert effects.sample([(40, (1, 2, 3))], 0.9) == (1, 2, 3)
    assert effects.sample([(50, (0, 0, 0)), (50, (9, 9, 9))], 0.5) == (9, 9, 9)


def test_old_two_colour_profile_is_converted():
    li = clean({"lighting": {"effect": "shift", "base": "#ff0000", "color2": "#0000ff"}})["lighting"]
    assert li["stops"] == [[0, "#ff0000"], [50, "#0000ff"]] and "color2" not in li
    li = clean({"lighting": {"stops": [[90, "#ffffff"], [5, "x"], 3, [400, "#000000"]], "size": 0, "direction": 1}})["lighting"]
    assert [s[0] for s in li["stops"]] == [5, 90, 100] and li["direction"] == "right" and li["size"] == 1


def test_direction_moves_the_right_way():
    pos = keys.positions("azerty")
    li = {**DEFAULT["lighting"], "effect": "reflect", "stops": [[0, "#ffffff"]], "size": 10, "speed": 50}

    def centre(direction, t, axis=0):
        f = effects.frame({**li, "direction": direction}, pos, t)
        total = sum(c[0] for h, c in f.items() if c[0] > 40)
        return sum(pos[h][axis] * c[0] for h, c in f.items() if c[0] > 40) / total
    assert centre("right", 0.6) < centre("right", 1.4) and centre("left", 0.6) > centre("left", 1.4)
    assert centre("down", 0.6, 1) < centre("down", 1.6, 1) and centre("up", 0.6, 1) > centre("up", 1.6, 1)


def test_presets_are_valid_and_own_colours_survive():
    pos = keys.positions("azerty")
    for name, values in effects.PRESETS:
        c = clean({"lighting": values})["lighting"]
        assert all(c[k] == v for k, v in values.items()), name
        c["keys"] = {"26": "#123456"}
        if c["effect"] != "reflect":
            assert effects.frame(c, pos, 3.3)[0x1A] == (0x12, 0x34, 0x56)


def test_screen_sleep_dims_the_keyboard(running, tmp_path, monkeypatch):
    for name, status, dpms in (("card1-DP-1", "connected", "Off"), ("card1-HDMI-A-1", "disconnected", "On")):
        (tmp_path / "drm" / name).mkdir(parents=True)
        (tmp_path / "drm" / name / "status").write_text(status + "\n")
        (tmp_path / "drm" / name / "dpms").write_text(dpms + "\n")
    assert sysinfo.screens_off(tmp_path / "drm")
    (tmp_path / "drm/card1-DP-1/dpms").write_text("On\n")
    assert not sysinfo.screens_off(tmp_path / "drm") and not sysinfo.screens_off(tmp_path / "rien")
    store, _, _, (kb,) = running
    asleep = []
    monkeypatch.setattr(engine, "screens_off", lambda: bool(asleep))
    edit(store, lighting={"effect": "static", "base": "#c80000", "screen_off": 50})
    assert wait(lambda: kb.port.leds and kb.port.leds[4] == (200, 0, 0))
    asleep.append(1)
    assert wait(lambda: kb.port.leds[4] == (100, 0, 0))
    asleep.clear()
    assert wait(lambda: kb.port.leds[4] == (200, 0, 0))


# --- applis ----------------------------------------------------------------------------------------------

def test_picture_maps_to_the_keys(tmp_path):
    from PIL import Image
    im = Image.new("RGB", (400, 137), "#0000ff")
    im.paste("#ff0000", (0, 0, 200, 137))
    im.save(tmp_path / "a.gif", save_all=True, append_images=[Image.new("RGB", (400, 137), "#00ff00")], duration=500)
    li = clean({"lighting": {"effect": "image", "image": str(tmp_path / "a.gif")}})["lighting"]
    pos = keys.positions("azerty")
    first, second = effects.frame(li, pos, 0.1), effects.frame(li, pos, 0.7)
    assert first[0x29][0] > 240 and first[0x4F][2] > 240 and second[0x29][1] > 240 and effects.frame(li, pos, 1.1) == first
    li["image"] = str(tmp_path / "absent.gif")
    assert set(effects.frame(li, pos, 0).values()) == {(0, 0, 0)}


MONITOR = """signal time=1.2 sender=org.freedesktop.DBus -> destination=:1.9 serial=2 member=NameAcquired
   string ":1.9"
method call time=1.3 sender=:1.7 -> destination=:1.2 serial=7 path=/org/x; interface=org.freedesktop.Notifications; member=Notify
   string "discord"
   uint32 0
   string "icon"
   string "Léa "la boss" (#général)"
   string "corps privé
sur deux lignes"
   array [
   ]
method return time=1.3 sender=:1.2 -> destination=:1.7
   uint32 4
"""


def test_notification_parsing_and_filter():
    assert list(notify.parse(MONITOR.splitlines(True))) == [("discord", 'Léa "la boss" (#général)')]
    n = notify.Notifications()
    n.apps = ["discord"]
    n.receive("Firefox", "x")
    assert n.pulse(time.monotonic()) == 0
    n.receive("Discord Canary", "Salut")
    now = time.monotonic()
    assert n.pulse(now) > 0.9 and n.text(now) == "Discord Canary\nSalut" and n.pulse(now + 3) == 0 and n.text(now + 7) == ""


def test_notification_flashes_the_board(running):
    store, e, _, (kb,) = running
    edit(store, lighting={"effect": "static", "base": "#000000"})
    store.set_state(notify_color="#00ff00")
    assert wait(lambda: kb.port.leds is not None and e.state.get("notify_color") == "#00ff00")
    e.notes.receive("discord", "Salut")
    assert wait(lambda: kb.port.leds[4][1] > 150)
    assert wait(lambda: kb.port.screen == oled.pack(oled.text("discord\nSalut")))
    assert wait(lambda: kb.port.leds[4] == (0, 0, 0)) and wait(lambda: kb.port.screen is None, 9)


def cs2(token, health=100, **more):
    return {"auth": {"token": token}, "provider": {"steamid": "7"}, "round": more.get("round", {}),
            "player": {"steamid": more.get("steamid", "7"), "activity": "playing",
                       "state": {"health": health, "flashed": more.get("flashed", 0)},
                       "weapons": {"weapon_0": {"state": "holstered"}, "weapon_1": {
                           "state": "active", "ammo_clip": 15, "ammo_clip_max": 30, "ammo_reserve": 90}}}}


def test_cs2_state_reaches_the_board(running):
    store, e, _, (kb,) = running
    store.set_state(cs2=True)
    token = store.state()["gsi_token"]
    store.set_state(gsi_token=token)
    assert wait(lambda: e.sense.token == token and e.sense._server)
    with pytest.raises(urllib.error.HTTPError):
        post("/cs2", cs2("faux"))
    with pytest.raises(urllib.error.HTTPError):
        post("/game_event", {"game": "X"})  # GameSense n'est pas activé
    post("/cs2", cs2(token, 50))
    assert wait(lambda: kb.port.leds and kb.port.leds[0x3F] != (0, 0, 0) and kb.port.leds[0x40] == (0, 0, 0))
    assert kb.port.leds[0x22] != (0, 0, 0) and kb.port.leds[0x24] == (0, 0, 0)
    assert wait(lambda: kb.port.screen == oled.pack(oled.text("50 PV  15/90")))
    post("/cs2", cs2(token, 50, round={"bomb": "planted"}))
    assert wait(lambda: kb.port.leds[0x52] == (255, 0, 0))
    post("/cs2", cs2(token, 50, flashed=255))
    assert wait(lambda: kb.port.leds[0x04] == (255, 255, 255))
    post("/cs2", cs2(token, 50, steamid="8"))  # on regarde un autre joueur
    assert wait(lambda: kb.port.leds is None)


def test_dota_events():
    e = gamesense.dota2_events({"hero": {"health_percent": 100, "mana_percent": 0, "alive": True, "level": 3}})
    assert e["vie"][0][0x45] == (0, 230, 90) and set(e["mana"][0].values()) == {(0, 0, 0)}
    assert "mort" in gamesense.dota2_events({"hero": {"health_percent": 0, "alive": False, "respawn_seconds": 9}})
    assert gamesense.dota2_events({}) == {}


def test_valve_file_goes_to_every_library(tmp_path):
    root, other = tmp_path / ".local/share/Steam", tmp_path / "Jeux"
    (root / "steamapps").mkdir(parents=True)
    cfg = other / "steamapps/common/Counter-Strike Global Offensive/game/csgo/cfg"
    cfg.mkdir(parents=True)
    (root / "steamapps/libraryfolders.vdf").write_text(f'"libraryfolders"\n{{\n "1"\n {{\n  "path"\t\t"{other}"\n }}\n}}\n')
    assert gamesense.install_valve("cs2", "ab" * 16, tmp_path) and not gamesense.install_valve("dota2", "ab" * 16, tmp_path)
    text = (cfg / "gamestate_integration_apexctl.cfg").read_text()
    assert f"127.0.0.1:{gamesense.PORT}/cs2" in text and "ab" * 16 in text and text.count("{") == text.count("}") == 3
    gamesense.remove_valve("cs2", tmp_path)
    assert not list(cfg.iterdir())


def gen3_board():
    port = sim.SimPort(P.TKL_GEN3)
    return port, device.Keyboard(port, P.TKL_GEN3)


def test_memory_trial_restores_everything_and_unlocks():
    from apexctl import __main__ as cli
    port, kb = gen3_board()
    before, store = list(port.slots), Store()
    names = []
    original = kb.write_slot
    kb.write_slot = lambda s, b: (names.append((s, onboard.name(b))), original(s, b))
    cli.try_memory(kb, store, say=lambda *_: None)
    assert names == [(4, "Config 5"), (4, "Essai apexctl"), (4, "Config 5")]
    assert port.slots == before and not kb.flash
    assert len(list(engine.backup_dir(store).glob("*.bin"))) == 5


def test_memory_trial_writes_nothing_on_an_unknown_format():
    from apexctl import __main__ as cli
    port, kb = gen3_board()
    port.slots[1] = bytes(P.SLOT_LEN)
    with pytest.raises(device.DeviceError):
        cli.try_memory(kb, Store(), say=lambda *_: None)
    assert not {r.data[1] for r in port.log} & {0x02, 0x03, 0xB1}


def test_memory_trial_recovers_from_lost_blocks():
    from apexctl import __main__ as cli
    port, kb = gen3_board()
    before, store, real, seen = list(port.slots), Store(), port.set_feature, []

    def lossy(data):
        if data[1] == 0x03:
            seen.append(1)
            if len(seen) in (30, 60):  # un bloc perdu pendant l'essai, un autre pendant la remise
                return
        real(data)
    port.set_feature = lossy
    with pytest.raises(device.DeviceError):
        cli.try_memory(kb, store, say=lambda *_: None)
    assert port.slots == before
    # coupure totale en plein essai : la relance remet la sauvegarde
    port.slots[4] = b"\xff" * P.SLOT_LEN
    port.set_feature = real
    cli.try_memory(kb, store, say=lambda *_: None)
    assert port.slots == before


def test_memory_command_unlocks_only_this_firmware(monkeypatch, capsys):
    from apexctl import __main__ as cli
    port, _ = gen3_board()
    monkeypatch.setattr(cli, "Keyboard", lambda: device.Keyboard(port, P.TKL_GEN3))
    monkeypatch.setattr("builtins.input", lambda _: "non")
    assert cli.main(["memoire"]) == 1 and Store().state()["memory_ok"] == "" and not port.log
    monkeypatch.setattr("builtins.input", lambda _: "oui")
    assert cli.main(["memoire"]) == 0, capsys.readouterr()
    assert Store().state()["memory_ok"] == "1642:1.19.7" != engine.memory_key(P.TKL_GEN3, "1.20.0")


@pytest.mark.parametrize("running", [P.TKL_GEN3], indirect=True)
def test_gen3_saves_after_the_trial(running):
    store, _, _, boards = running
    store.set_state(memory_ok="1642:1.19.7")
    boards[0].kb.port.unplugged = True
    edit(store, lighting={"effect": "static"})  # un envoi révèle le débranchement
    assert wait(lambda: len(boards) == 2 and engine.read_status().get("flash"), 12)
    store.save(clean({"analog": {"managed": True, "default": {"act": 10}}, "oled": {"mode": "text", "text": "Azog"}}), "Jeu")
    assert "relue" in ask("save", slot=4, profile="Jeu")["done"]
    blob = boards[1].kb.port.slots[4]
    assert (blob[onboard.ACT_H], blob[onboard.ACT_L]) == P.ACTUATION_GEN3[9]
    assert blob[onboard.OLED:onboard.OLED + 640] == P.by_columns(oled.pack(oled.text("Azog")))


def test_a_setting_from_the_terminal_ends_the_pause(running):
    store, _, _, (kb,) = running
    ask("activate", slot=4)
    assert store.state()["paused"]
    assert main(["oled", "text", "Azog"]) == 0
    assert wait(lambda: kb.port.screen == oled.pack(oled.text("Azog"))) and not store.state()["paused"]


def test_screen_diagnosis_tries_everything_and_restores(monkeypatch, tmp_path, capsys):
    from apexctl import __main__ as cli
    port, _ = gen3_board()
    monkeypatch.setattr(cli, "Keyboard", lambda: device.Keyboard(port, P.TKL_GEN3))
    monkeypatch.setattr(cli.Path, "home", lambda: tmp_path)
    seen = []

    def answer(question):
        seen.append(port.screen)
        return "o"
    monkeypatch.setattr("builtins.input", answer)
    assert cli.main(["test", "--ecran"]) == 0
    assert seen[1:5] == [oled.pack(oled.text(f"TEST {i}")) for i in (1, 2, 3, 4)]
    assert seen[7] == b"\xff" * 640 and seen[8] is None and port.leds is None
    report = (tmp_path / "apexctl-ecran.txt").read_text()
    assert report.count("[VU]") == 8 and not {r.data[1] for r in port.log} & {0x02, 0x03, 0xB1}


def test_inverted_screen_keeps_the_drawing():
    lit = lambda data: sum(b.bit_count() for b in data)
    for im in (oled.text("Salut Azog"), oled.clock(time.localtime()), oled.monitor({}), oled.media(None)):
        normal, inverted = oled.pack(im), oled.pack(im, True)
        assert 0 < lit(normal) and lit(normal) + lit(inverted) == 128 * 40
        assert not any(a & b for a, b in zip(normal, inverted, strict=True))
