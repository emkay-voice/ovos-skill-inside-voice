"""The skill on a FakeBus, with a plugin that answers like the real one."""
import base64
import datetime
import itertools
import json
import os
import re
import tempfile
from pathlib import Path
from xml.dom import minidom

import pytest

_TMP = tempfile.mkdtemp(prefix="inside-voice-tests-")
os.environ["XDG_CONFIG_HOME"] = os.path.join(_TMP, "config")
os.environ["XDG_DATA_HOME"] = os.path.join(_TMP, "data")

from ovos_bus_client.message import Message  # noqa: E402
from ovos_utils.fakebus import FakeBus  # noqa: E402

import ovos_skill_inside_voice as package  # noqa: E402
from ovos_skill_inside_voice import InsideVoiceSkill, clock_minutes, gauge, in_evening  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
#: Emkay's languages (emkay-voice/design's languages.json) have every text. Other
#: languages come one file at a time from OVOS Localize, so they may be partial.
LANGS = ["ca-ES", "da-DK", "de-DE", "en-US", "es-ES", "eu-ES", "fr-FR", "gl-ES", "it-IT", "nb-NO", "nl-NL",
         "pt-BR", "pt-PT", "sv-SE"]
_ids = itertools.count(1)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


class Plugin:
    """ovos-audio-transformer-plugin-noise-level, as the skill sees it."""

    def __init__(self, bus):
        self.watching, self.heard = None, {"db": 50, "calibrated": False}
        bus.on("ovos.noise.status", lambda m: bus.emit(m.response(self.heard)))
        bus.on("ovos.noise.calibrate", lambda m: bus.emit(m.response(
            {"db": m.data["db"], "calibrated": True} if self.heard["db"] else {"error": "nothing heard yet"})))

        def watch(m):
            self.watching = m.data
            bus.emit(m.response({}))

        def unwatch(m):
            self.watching = None
            bus.emit(m.response({}))
        bus.on("ovos.noise.watch", watch)
        bus.on("ovos.noise.unwatch", unwatch)


@pytest.fixture
def skill(monkeypatch):
    monkeypatch.setattr(package, "is_gui_connected", lambda bus: s.has_screen)
    monkeypatch.setattr(package, "TIMEOUT", 0.05)
    InsideVoiceSkill.__del__ = lambda self: None
    InsideVoiceSkill.lang = property(lambda self: getattr(self, "_test_lang", "en-US"),
                                     lambda self, value: setattr(self, "_test_lang", value))
    bus = FakeBus()
    s = InsideVoiceSkill(bus=bus, skill_id=f"ovos-skill-inside-voice.test{next(_ids)}")
    s.has_screen = True
    s.plugin = Plugin(bus)
    s.said, s.faces, s.sounds, s.timers = [], [], [], []
    s.speak_dialog = lambda name, data=None, **k: s.said.append((name, data) if data else name)
    s.play_audio = lambda path, **k: s.sounds.append(Path(path))
    bus.on("ovos.face.expression", lambda m: s.faces.append(m.data["name"]))
    s.pages, s.released = [], []
    s.gui.show_page = lambda name, **k: s.pages.append(name)
    s.gui.release = lambda: s.released.append(True)

    class Timer:
        def __init__(self, seconds, fn):
            self.seconds, self.fn, self.cancelled = seconds, fn, False

        def cancel(self):
            self.cancelled = True

    def later(seconds, fn):
        s.timers.append(Timer(seconds, fn))
        return s.timers[-1]
    s._later = later
    s.t = 1000.0
    s._clock = lambda: s.t
    s._now = lambda: datetime.datetime(2026, 12, 22, 12, 0)
    yield s
    s.shutdown()


def say(skill, handler, utterance=""):
    skill.said.clear()
    getattr(skill, "handle_" + handler)(Message("intent", {"utterance": utterance}))
    return skill.said


def noise(skill, kind, **data):
    skill.bus.emit(Message("ovos.noise." + kind, {"id": skill.skill_id, "db": 70, "loud": kind == "loud", **data}))


def ask(skill, what, **data):
    answers = []
    skill.bus.once(f"ovos.inside_voice.{what}.response", answers.append)
    skill.bus.emit(Message(f"ovos.inside_voice.{what}", data))
    return answers[0].data


# -- how loud ---------------------------------------------------------------------

@pytest.mark.parametrize("db,band", [(35, 1), (50, 2), (60, 3), (70, 4), (90, 5)])
def test_how_loud(skill, db, band):
    skill.plugin.heard = {"db": db, "calibrated": True}
    assert say(skill, "how_loud") == [(f"loud_{band}", {"db": db})]


def test_a_guess_is_said_to_be_one_once(skill):
    assert say(skill, "how_loud")[1:] == ["a_guess"]
    assert say(skill, "how_loud")[1:] == []


def test_before_anything_was_heard(skill):
    skill.plugin.heard = {"db": None}
    assert say(skill, "how_loud") == ["nothing_heard"]


def test_without_the_plugin_it_says_so(skill):
    for name in ("status", "watch", "calibrate"):
        skill.bus.remove_all_listeners("ovos.noise." + name)
    assert say(skill, "how_loud") == ["not_installed"]
    assert say(skill, "calm_mode") == ["not_installed"]
    assert skill.mode is None and not skill.pages
    assert say(skill, "evening_on") == ["not_installed"]
    assert skill._setting("evening") is False


# -- keeping an eye on it ------------------------------------------------------------

def test_it_watches_with_the_modes_limit(skill):
    assert say(skill, "calm_mode") == ["start_calm"]
    assert skill.plugin.watching == {"id": skill.skill_id, "limit_db": 62, "hold": 3, "levels": True}
    say(skill, "group_mode")
    assert skill.plugin.watching["limit_db"] == 70
    say(skill, "silent_mode")
    assert skill.plugin.watching["limit_db"] == 48
    assert say(skill, "off") == ["stopped"]
    assert skill.plugin.watching is None and skill.released
    assert say(skill, "off") == ["not_watching"]


def test_the_face_then_shh_then_words(skill):
    say(skill, "calm_mode")
    skill.said.clear()
    noise(skill, "loud", seconds=3)
    assert skill.faces == ["surprised"] and not skill.sounds and not skill.said
    skill.t += 5
    noise(skill, "loud", seconds=8)
    assert len(skill.sounds) == 1 and skill.sounds[0].is_file() and not skill.said
    skill.t += 5
    noise(skill, "loud", seconds=13)
    assert len(skill.sounds) == 1                       # not again right away
    skill.t += 5
    noise(skill, "loud", seconds=18)
    assert skill.said == ["please"]
    skill.t += 5
    noise(skill, "loud", seconds=23)
    assert skill.said == ["please"] and len(skill.sounds) == 1
    noise(skill, "calm")
    assert skill.faces[-1] == "happy"


@pytest.mark.parametrize("reaction,sounds,said", [("face", 0, 0), ("sound", 1, 0)])
def test_no_further_than_the_setting(skill, reaction, sounds, said):
    skill.settings["reaction"] = reaction
    say(skill, "calm_mode")
    skill.said.clear()
    noise(skill, "loud", seconds=8)
    noise(skill, "loud", seconds=18)
    assert (len(skill.sounds), len(skill.said)) == (sounds, said)


def test_somebody_elses_watch_is_not_ours(skill):
    say(skill, "calm_mode")
    noise(skill, "loud", id="another-skill", seconds=30)
    assert not skill.faces and not skill.sounds


def test_for_ten_minutes(skill):
    assert say(skill, "calm_mode", "use inside voices for 10 minutes") == [
        "start_calm", ("for_minutes", {"minutes": "10 minutes"})]
    assert skill.timers[-1].seconds == 600
    skill.said.clear()
    skill.timers[-1].fn()
    assert skill.said == ["time_up_quiet"] and skill.mode is None and skill.plugin.watching is None


def test_a_new_start_cancels_the_old_end(skill):
    say(skill, "calm_mode", "for 10 minutes")
    timer = skill.timers[-1]
    say(skill, "group_mode")
    assert timer.cancelled


def test_how_did_we_do(skill):
    assert say(skill, "how_did_we_do") == ["not_watched"]
    say(skill, "calm_mode")
    for _ in range(9):
        noise(skill, "level", db=50, loud=False)
    assert say(skill, "how_did_we_do") == ["did_well"]
    noise(skill, "loud", seconds=3)
    noise(skill, "loud", seconds=8)                     # still the same time
    noise(skill, "level", db=70, loud=True)
    assert say(skill, "how_did_we_do") == [("did_loud_once", {"times": 1, "percent": 90})]
    noise(skill, "calm")
    noise(skill, "loud", seconds=3)
    say(skill, "off")
    assert say(skill, "how_did_we_do") == [("did_loud", {"times": 2, "percent": 90})]


def test_the_listener_starts_again(skill):
    say(skill, "calm_mode")
    skill.plugin.watching = None
    skill.bus.emit(Message("ovos.noise.ready"))
    assert skill.plugin.watching["limit_db"] == 62


def test_stop_stops_it(skill):
    assert not skill.can_stop()
    say(skill, "calm_mode")
    assert skill.can_stop() and skill.stop() and skill.mode is None


# -- the screen ------------------------------------------------------------------------

def test_the_meter_is_drawn_only_when_it_moves(skill):
    say(skill, "calm_mode")
    assert skill.pages == ["SYSTEM_ImageFrame"]
    noise(skill, "level", db=50, loud=False)
    first = skill.gui["image"]
    noise(skill, "level", db=50, loud=False)
    assert skill.gui["image"] is first
    noise(skill, "level", db=70, loud=True)
    assert skill.gui["image"] != first and len(skill.pages) == 1


@pytest.mark.parametrize("why", ["no screen", "turned off"])
def test_no_meter(skill, why):
    skill.has_screen = why != "no screen"
    skill.settings["meter"] = why != "turned off"
    say(skill, "calm_mode")
    noise(skill, "level", db=50, loud=False)
    assert not skill.pages


@pytest.mark.parametrize("db,colour", [(20, gauge.GREEN), (59, gauge.AMBER), (99, gauge.RED)])
def test_the_picture(db, colour):
    svg = gauge.svg(db, 62, db > 62, "about {db} dB", "<Inside & voices>")
    minidom.parseString(svg)
    assert f'font-weight="bold" fill="{colour}">about {db} dB' in svg
    assert base64.b64decode(gauge.picture(db, 62, False, "{db}", "x").split(",")[1]).startswith(b"<svg")


# -- every evening -----------------------------------------------------------------------

def test_evening_hours():
    assert clock_minutes("20:30") == 1230 and clock_minutes("7") == 420
    assert clock_minutes("25:00") is None and clock_minutes("soon") is None
    assert in_evening(21 * 60, 1200, 420) and in_evening(60, 1200, 420) and not in_evening(720, 1200, 420)
    assert in_evening(1210, 1200, 1300) and not in_evening(1300, 1200, 1300)


@pytest.mark.parametrize("lang,utterance,start", [
    ("en-US", "use inside voices after 8", "20:00"),
    ("en-US", "use inside voices after 9:30", "21:30"),
    ("da-DK", "brug indestemme efter klokken 20", "20:00"),
    ("da-DK", "brug indestemme efter klokken 21.15", "21:15"),
    ("en-US", "use inside voices in the evening", "20:00")])
def test_the_time_it_heard(skill, lang, utterance, start):
    skill.lang = lang
    assert say(skill, "evening_on", utterance)[0][0] == "evening_on"
    assert skill._setting("evening") is True and skill._setting("evening_start") == start


def test_evening_comes_and_goes(skill):
    say(skill, "evening_on")
    assert skill.plugin.watching is None                # it is noon
    skill._now = lambda: datetime.datetime(2026, 12, 22, 20, 5)
    skill.timers[-1].fn()
    assert skill.plugin.watching["limit_db"] == 60 and skill.plugin.watching["levels"] is False
    skill._now = lambda: datetime.datetime(2026, 12, 23, 7, 0)
    skill.timers[-1].fn()
    assert skill.plugin.watching is None


def evening(skill):
    skill._now = lambda: datetime.datetime(2026, 12, 22, 21, 0)
    say(skill, "evening_on")
    skill.said.clear()


def test_at_home_it_only_makes_a_face(skill):
    evening(skill)
    noise(skill, "loud", seconds=3)
    noise(skill, "loud", seconds=40)
    assert skill.faces and not skill.sounds and not skill.said


def test_without_a_face_it_says_shh(skill):
    skill.has_screen = False
    evening(skill)
    noise(skill, "loud", seconds=40)
    assert len(skill.sounds) == 1 and not skill.said


def test_what_someone_asked_for_goes_before_the_evening(skill):
    evening(skill)
    say(skill, "silent_mode")
    assert skill.plugin.watching["limit_db"] == 48
    say(skill, "off")
    assert skill.plugin.watching["limit_db"] == 60      # the evening goes on
    assert say(skill, "evening_off") == ["evening_off"]
    assert skill.plugin.watching is None


def test_no_timer_when_evenings_are_not_watched(skill):
    say(skill, "evening_off")
    assert not [t for t in skill.timers if not t.cancelled]


# -- calibrating, and the control panel ------------------------------------------------------

def test_calibrate(skill):
    assert say(skill, "calibrate", "calibrate the noise meter to 55 decibels") == [("calibrated", {"db": 55})]
    assert say(skill, "calibrate", "calibrate the noise meter") == ["calibrate_how"]
    skill.plugin.heard = {"db": None}
    assert say(skill, "calibrate", "calibrate the noise meter to 55 decibels")[0][0] == "calibrate_how"


def test_the_panel(skill):
    assert ask(skill, "status")["nothing"] is True
    assert ask(skill, "start", mode="group") == {"started": True}
    status = ask(skill, "status")
    assert status["watching"] and status["is_group"] and not status["is_calm"] and status["db"] == 50
    assert status["guess"] is True and status["nothing"] is False
    assert ask(skill, "start", mode="party") == {"started": False} and skill.mode == "group"
    assert ask(skill, "stop") == {"stopped": True}
    assert ask(skill, "calibrate", db=60)["calibrated"] is True


def test_bad_settings_fall_back(skill):
    skill.settings.update({"limit_calm": "loud", "reaction": "scream", "evening_start": "late", "limit_group": "75"})
    assert skill._setting("limit_calm") == 62 and skill._setting("reaction") == "voice"
    assert skill._setting("evening_start") == "20:00" and skill._setting("limit_group") == 75


# -- the texts ---------------------------------------------------------------------------------

FIELD = re.compile(r"\{\w+\}")


def test_every_language_has_every_text():
    en = ROOT / "locale/en-US"
    for lang in LANGS:
        here = ROOT / "locale" / lang
        assert {p.name for p in here.iterdir()} == {p.name for p in en.iterdir()}, lang
        for f in en.glob("*.dialog"):
            want = set(FIELD.findall(f.read_text(encoding="utf-8").splitlines()[0]))
            for line in (here / f.name).read_text(encoding="utf-8").splitlines():
                assert line.strip() and set(FIELD.findall(line)) == want, (lang, f.name)
        for name in ("words.json", "controlpanel.json"):
            a, b = load(en / name), load(here / name)
            assert set(a) == set(b), (lang, name)
            assert all(set(FIELD.findall(a[k])) == set(FIELD.findall(b[k])) for k in a), (lang, name)
        assert load(here / "skill.json")["skill_id"] == "ovos-skill-inside-voice.emkay-voice"


def test_every_dialog_and_intent_the_code_names_is_there():
    code = (ROOT / "__init__.py").read_text(encoding="utf-8")
    intents = set(re.findall(r'intent_handler\("(\w+)\.intent"\)', code))
    assert intents == {p.stem for p in (ROOT / "locale/en-US").glob("*.intent")}
    for name in (p.stem for p in (ROOT / "locale/en-US").glob("*.dialog")):
        assert f'"{name}"' in code or name.startswith("start_"), name


def test_golden_utterances():
    intents = {p.name for p in (ROOT / "locale/en-US").glob("*.intent")}
    for lang in LANGS:
        rows = [json.loads(line) for line in (ROOT / f"test/end2end/golden_utterances_{lang}.jsonl")
                .read_text(encoding="utf-8").splitlines()]
        assert {r["intent_label"] for r in rows} == intents, lang


def test_the_panel_page():
    page, strings = load(ROOT / "controlpanel.json"), load(ROOT / "locale/en-US/controlpanel.json")

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                yield key, value
                yield from walk(value)
        elif isinstance(node, list):
            for value in node:
                yield from walk(value)
    pairs = list(walk(page))
    labels = {v for k, v in pairs if isinstance(v, str) and v.startswith("iv.")}
    assert labels == set(strings)
    assert {v for k, v in pairs if k in ("send", "query")} == {
        "ovos.inside_voice." + x for x in ("status", "start", "stop", "calibrate")}
    defaults = {f["name"]: f["default"] for b in page["blocks"] if b.get("save", {}).get("settings")
                for f in b["fields"]}
    assert defaults == package.DEFAULTS
