"""The camera's microphone is switched on only after the video streams.

Run from RAM the firmware dies if its microphone is streaming before the
video is opened. A WirePlumber rule keeps the sound card off through the
boot; these tests pin the half that switches it on again.
"""

import json
import subprocess

from opal_c1.adapters import microphone
from opal_c1.core import model


def card(active, product="0xf63b", profiles=None, vendor="0x03e7", ident=83):
    if profiles is None:
        profiles = [
            {"index": 0, "name": "off", "priority": 0, "available": "yes"},
            {"index": 1, "name": "input:analog-stereo", "priority": 65, "available": "unknown"},
            {"index": 2, "name": "input:iec958-stereo", "priority": 55, "available": "unknown"},
            {"index": 3, "name": "pro-audio", "priority": 1, "available": "yes"},
        ]
    return {
        "id": ident,
        "type": "PipeWire:Interface:Device",
        "info": {
            "props": {
                "media.class": "Audio/Device",
                "device.vendor.id": vendor,
                "device.product.id": product,
            },
            "params": {"Profile": [{"index": 0, "name": active}], "EnumProfile": profiles},
        },
    }


class FakePipeWire:
    """Answers pw-dump from a list of cards and obeys pw-cli set-param."""

    def __init__(self, objects, obey=True):
        self.objects, self.obey, self.calls = objects, obey, []

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        if argv[0] == "pw-dump":
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.objects), "")
        if argv[:2] == ["pw-cli", "set-param"] and self.obey:
            for obj in self.objects:
                if str(obj["id"]) == argv[2]:
                    index = int(argv[4].split("index:")[1].split(",")[0])
                    name = obj["info"]["params"]["EnumProfile"][index]["name"]
                    obj["info"]["params"]["Profile"] = [{"index": index, "name": name}]
        return subprocess.CompletedProcess(argv, 0, "", "")


def everything(_name):
    return "/usr/bin/x"


def test_the_feed_must_have_streamed_before_the_microphone_is_due():
    assert not model.hybrid_microphone_due(0.0)
    assert not model.hybrid_microphone_due(model.HYBRID_MICROPHONE_SECONDS - 0.1)
    assert model.hybrid_microphone_due(model.HYBRID_MICROPHONE_SECONDS)


def test_finds_the_ram_booted_card_and_its_best_capture_profile():
    assert microphone.ram_card([card("off")]) == (83, "off", 1)


def test_ignores_the_stored_firmware_and_other_vendors():
    assert microphone.ram_card([card("off", product="0xf63d")]) is None
    assert microphone.ram_card([card("off", vendor="0x046d")]) is None
    assert microphone.ram_card([{"id": 1, "info": None}, {"id": 2}]) is None


def test_a_card_without_a_capture_profile_has_no_target():
    only_off = [{"index": 0, "name": "off", "priority": 0, "available": "yes"}]
    assert microphone.ram_card([card("off", profiles=only_off)]) == (83, "off", None)
    unavailable = only_off + [
        {"index": 1, "name": "input:analog-stereo", "priority": 65, "available": "no"}
    ]
    assert microphone.ram_card([card("off", profiles=unavailable)]) == (83, "off", None)


def test_switches_an_off_card_on_without_saving_the_choice():
    pw = FakePipeWire([card("off")])
    assert microphone.switch_on(run=pw, which=everything) == microphone.SWITCHED_ON
    sent = [c for c in pw.calls if c[0] == "pw-cli"]
    assert sent == [["pw-cli", "set-param", "83", "Profile", "{ index: 1, save: false }"]]


def test_leaves_a_card_that_is_already_on_alone():
    # Every machine without the rule file: nothing may be changed there.
    pw = FakePipeWire([card("input:analog-stereo")])
    assert microphone.switch_on(run=pw, which=everything) == microphone.ALREADY_ON
    assert all(c[0] == "pw-dump" for c in pw.calls)
    pw = FakePipeWire([card("pro-audio")])
    assert microphone.switch_on(run=pw, which=everything) == microphone.ALREADY_ON


def test_reports_a_missing_card_and_a_card_that_stays_off():
    assert microphone.switch_on(run=FakePipeWire([]), which=everything) == microphone.NO_CARD
    stubborn = FakePipeWire([card("off")], obey=False)
    assert microphone.switch_on(run=stubborn, which=everything) == microphone.FAILED


def test_without_pipewire_there_is_nothing_to_do():
    pw = FakePipeWire([card("off")])
    assert microphone.switch_on(run=pw, which=lambda _n: None) == microphone.NO_PIPEWIRE
    assert pw.calls == []

    def broken(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 5)

    assert microphone.switch_on(run=broken, which=everything) == microphone.NO_PIPEWIRE


def test_rule_file_is_looked_for_where_wireplumber_reads(tmp_path):
    assert not microphone.rule_installed(home=tmp_path)
    place = tmp_path / ".config/wireplumber/wireplumber.conf.d"
    place.mkdir(parents=True)
    (place / microphone.RULE_FILE).write_text("")
    assert microphone.rule_installed(home=tmp_path)


def test_a_stored_profile_for_the_camera_is_reported(tmp_path):
    assert microphone.stored_profile(home=tmp_path) is None
    state = tmp_path / ".local/state/wireplumber"
    state.mkdir(parents=True)
    (state / "default-profile").write_text(
        "[default-profile]\nbluez_card.00_11=a2dp-sink\n"
    )
    assert microphone.stored_profile(home=tmp_path) is None
    (state / "default-profile").write_text(
        "[default-profile]\nalsa_card.usb-Opal_Opal_C1_0000-03=input:analog-stereo\n"
    )
    assert microphone.stored_profile(home=tmp_path) == "input:analog-stereo"


def test_the_shipped_rule_matches_only_the_ram_booted_camera():
    from pathlib import Path

    rule = (Path(__file__).parent.parent / "packaging" / microphone.RULE_FILE).read_text()
    body = "\n".join(l for l in rule.splitlines() if not l.startswith("##"))
    assert body.count('device.product.id = "0xf63b"') == 2
    assert "f63d" not in body
    assert "api.acp.auto-profile = false" in body
    assert 'priorities = [ "off" ]' in body
