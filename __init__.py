# Copyright 2026 emkay-voice
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Inside voice: how loud are we, and could we keep it down a little?

Ask how loud it is, or ask it to keep an eye on the noise: in a class, at the
dinner table, or at home every evening after a certain time. When it gets too
loud the face shows it first, then comes a soft "shh", and only then words -
and always "we", never a name.

The listening is done by ovos-audio-transformer-plugin-noise-level, which
turns the room's sound into one number on the device and keeps none of it.
This skill only talks to it over the bus (ovos.noise.*). Made for Emkay, works
on any OpenVoiceOS. See README.md.
"""
import datetime
import re
import threading
import time

from ovos_bus_client.message import Message
from ovos_utils import classproperty
from ovos_utils.gui import is_gui_connected
from ovos_utils.process_utils import RuntimeRequirements
from ovos_workshop.decorators import intent_handler
from ovos_workshop.skills import OVOSSkill

from .gauge import picture

BUS = "ovos.inside_voice."
#: how long to wait for the plugin's answer (seconds)
TIMEOUT = 2.0
#: what it can keep an eye on
MODES = ("calm", "group", "silent")
DEFAULTS = {
    "limit_calm": 62,
    "limit_group": 70,
    "limit_silent": 48,
    "limit_evening": 60,
    "reaction": "voice",             # how far it goes: face, sound or voice
    "meter": True,                   # the meter on the screen while it keeps an eye on the noise
    "evening": False,
    "evening_start": "20:00",
    "evening_end": "07:00",
    "evening_reaction": "face",      # at home, words can make a quarrel worse
}
REACTIONS = ("face", "sound", "voice")
#: how many seconds of noise before each: the face at once, then "shh", then words
SOUND_AFTER = 8
VOICE_AFTER = 18
#: and this long between two of the same (seconds)
SOUND_PAUSE = 30
VOICE_PAUSE = 60
#: how often it looks whether it is evening (seconds)
CHECK_SECONDS = 30
#: "about as loud as ...": up to these decibels
BANDS = ((42, "loud_1"), (52, "loud_2"), (64, "loud_3"), (75, "loud_4"), (999, "loud_5"))


def clock_minutes(text):
    """"20:30" as minutes after midnight, or None."""
    m = re.fullmatch(r"\s*(\d{1,2})(?:[:.](\d{2}))?\s*", str(text))
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    return hour * 60 + minute if hour < 24 and minute < 60 else None


def in_evening(now, start, end):
    """Is ``now`` from ``start`` to ``end`` (minutes; the end is usually the next morning)?"""
    return start <= now < end if start <= end else now >= start or now < end


class InsideVoiceSkill(OVOSSkill):

    @classproperty
    def runtime_requirements(self):
        return RuntimeRequirements(
            internet_before_load=False, network_before_load=False,
            requires_internet=False, requires_network=False,
            no_internet_fallback=True, no_network_fallback=True)

    def __init__(self, *args, **kwargs):
        self._clock = time.monotonic             # the tests use their own
        self._now = datetime.datetime.now        # the tests use their own
        self.mode = None                         # what someone asked it to keep an eye on
        self.evening = False                     # it is evening, and that is watched
        self._seconds = self._calm_seconds = 0   # how it went, since it was asked
        self._times = 0
        self._loud = False
        self._face = None
        self._next_sound = self._next_voice = 0.0
        self._screen = True
        self._shown_db = None
        self._guess_said = False
        self._end_timer = self._evening_timer = None
        super().__init__(*args, **kwargs)

    def initialize(self):
        for kind, handler in (("ready", self.handle_ready), ("level", self.handle_level),
                              ("loud", self.handle_loud), ("calm", self.handle_calm)):
            self.add_event("ovos.noise." + kind, handler)
        for kind, handler in (("status", self.handle_panel_status), ("start", self.handle_panel_start),
                              ("stop", self.handle_panel_stop), ("calibrate", self.handle_panel_calibrate)):
            self.add_event(BUS + kind, handler)
        self.settings_change_callback = self._settings_changed
        self._look_at_the_clock()

    def shutdown(self):
        for timer in (self._end_timer, self._evening_timer):
            if timer:
                timer.cancel()
        self.bus.emit(Message("ovos.noise.unwatch", {"id": self.skill_id}))
        super().shutdown()

    # -- settings and texts ----------------------------------------------------

    def _setting(self, key):
        value = self.settings.get(key, DEFAULTS[key])
        default = DEFAULTS[key]
        try:
            if isinstance(default, bool):
                return value if isinstance(value, bool) else str(value).strip().lower() in ("true", "1", "yes", "on")
            if isinstance(default, int):
                return max(30, min(100, int(float(value))))
        except (TypeError, ValueError):
            return default
        if key.endswith("reaction"):
            return value if value in REACTIONS else default
        return value if clock_minutes(value) is not None else default

    def _store(self, **values):
        self.settings.update(values)
        self.settings.store()

    def _settings_changed(self):
        """The control panel saved the settings: use them now."""
        self._look_at_the_clock()
        self._apply()

    def _words(self):
        return self.resources.load_json_file("words.json")

    def _for_minutes(self, minutes):
        return self._words()["minute" if minutes == 1 else "minutes"].format(n=minutes)

    # -- asking the plugin ---------------------------------------------------------

    def _ask(self, what, data=None, quiet=False):
        """Send ovos.noise.<what> and return what the plugin answered, or None."""
        reply = self.bus.wait_for_response(Message("ovos.noise." + what, dict(data or {}, id=self.skill_id)),
                                           timeout=TIMEOUT)
        if reply is None and not quiet:
            self.speak_dialog("not_installed")
        return reply.data if reply else None

    def _what(self):
        """What is watched now: what someone asked for, else the evening, else None."""
        return self.mode or ("evening" if self.evening else None)

    def _reaction(self):
        reaction = self._setting("reaction" if self.mode else "evening_reaction")
        if reaction == "face" and not self._screen:
            return "sound"                       # no face to show it: a soft "shh" instead
        return reaction

    def _watch_data(self):
        what = self._what()
        return {"id": self.skill_id, "limit_db": self._setting("limit_" + what),
                "hold": 2 if what == "silent" else 3, "levels": bool(self.mode)}

    def _apply(self):
        """Tell the plugin what to watch now, without waiting for its answer."""
        if self._what():
            self.bus.emit(Message("ovos.noise.watch", self._watch_data()))
        else:
            self.bus.emit(Message("ovos.noise.unwatch", {"id": self.skill_id}))

    def handle_ready(self, message):
        """The listener started (again): it doesn't know what we asked for."""
        if self._what():
            self._apply()

    # -- keeping an eye on the noise --------------------------------------------------

    def start(self, mode, minutes=None):
        """Keep an eye on the noise. False when nothing listens to the room."""
        before, self.mode = self.mode, mode
        if self._ask("watch", self._watch_data()) is None:
            self.mode = before
            return False
        self._seconds = self._calm_seconds = self._times = 0
        self._loud, self._face, self._shown_db = False, None, None
        self._next_sound = self._next_voice = 0.0
        self._screen = is_gui_connected(self.bus)
        self._until(minutes)
        self._draw(self._setting("limit_" + mode) - 15)
        return True

    def end(self):
        """Stop keeping an eye on it (the evening goes on, if it is evening)."""
        was, self.mode = self.mode, None
        self._until(None)
        if was:
            self._apply()
            self._loud = False
            if self._shown_db is not None:
                self.gui.release()
                self._shown_db = None
        return bool(was)

    def _until(self, minutes):
        if self._end_timer:
            self._end_timer.cancel()
        self._end_timer = self._later(minutes * 60, self._time_up) if minutes else None

    def _later(self, seconds, fn):
        timer = threading.Timer(seconds, fn)
        timer.daemon = True
        timer.start()
        return timer

    def _time_up(self):
        if self.end():
            self._show_face("proud" if not self._times else "happy", 5)
            self.speak_dialog("time_up_quiet" if not self._times else "time_up")

    def _ours(self, message):
        return message.data.get("id") == self.skill_id and self._what()

    def handle_level(self, message):
        """Once a second while someone asked: the meter, and how it goes."""
        if not self._ours(message) or not self.mode:
            return
        self._seconds += 1
        self._calm_seconds += not message.data["loud"]
        self._draw(message.data["db"], message.data["loud"])

    def handle_loud(self, message):
        """Too loud, for ``seconds`` now: the face first, then a sound, then words."""
        if not self._ours(message):
            return
        seconds = message.data.get("seconds", 0)
        if not self._loud:
            self._loud = True
            self._times += 1
        self._show_face("surprised" if seconds < SOUND_AFTER else "dizzy", 6)
        far, now = REACTIONS.index(self._reaction()), self._clock()
        if far >= 2 and seconds >= VOICE_AFTER and now >= self._next_voice:
            self._next_voice, self._next_sound = now + VOICE_PAUSE, now + SOUND_PAUSE
            self.speak_dialog("please_silent" if self.mode == "silent" else "please")
        elif far >= 1 and seconds >= SOUND_AFTER and now >= self._next_sound:
            self._next_sound = now + SOUND_PAUSE
            self.play_audio(f"{self.root_dir}/sounds/shh.wav", instant=True)

    def handle_calm(self, message):
        if self._ours(message) and self._loud:
            self._loud = False
            self._show_face("happy", 4)

    def _show_face(self, name, seconds):
        self.bus.emit(Message("ovos.face.expression", {"name": name, "seconds": seconds}))

    def _draw(self, db, loud=False):
        """The meter on the screen: drawn again only when it moved."""
        if not self._screen or not self._setting("meter"):
            return
        shown = (round(db / 2), bool(loud))
        if shown == self._shown_db:
            return
        words = self._words()
        self.gui["image"] = picture(db, self._setting("limit_" + self.mode), loud, words["about"],
                                    words["mode_" + self.mode])
        if self._shown_db is None:
            self.gui["title"] = self.gui["caption"] = ""
            self.gui["fill"] = "PreserveAspectFit"
            self.gui["background_color"] = "#101820"
            self.gui.show_page("SYSTEM_ImageFrame", override_idle=True)
        self._shown_db = shown

    # -- every evening ----------------------------------------------------------------

    def _look_at_the_clock(self):
        """Is it evening now? Looks again every half minute, only while evenings are watched."""
        if self._evening_timer:
            self._evening_timer.cancel()
            self._evening_timer = None
        now = self._now()
        evening = self._setting("evening") and in_evening(
            now.hour * 60 + now.minute, clock_minutes(self._setting("evening_start")),
            clock_minutes(self._setting("evening_end")))
        if evening != self.evening:
            self.evening = evening
            self._loud = False
            if evening:
                self._screen = is_gui_connected(self.bus)
            if not self.mode:
                self._apply()
        if self._setting("evening"):
            self._evening_timer = self._later(CHECK_SECONDS, self._look_at_the_clock)

    def _heard_time(self, utterance, said=None):
        """The time in "after 8", as "20:00"; an hour before noon is the evening's. None
        without one. ``said`` is the intent's own time, for one in words ("eight")."""
        minutes = None
        m = re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?\b", utterance)
        if m:
            minutes = clock_minutes(m.group(0))
        elif said:
            try:
                from ovos_date_parser import extract_datetime
                midnight = self._now().replace(hour=0, minute=0, second=0, microsecond=0)
                found = extract_datetime(said, lang=self.lang, anchorDate=midnight)
                minutes = found[0].hour * 60 + found[0].minute if found else None
            except Exception as e:           # a language without it: the time in the settings
                self.log.debug(f"no time in {said!r}: {e}")
        if minutes is None:
            return None
        if 4 * 60 <= minutes < 12 * 60:
            minutes += 12 * 60
        return f"{minutes // 60:02d}:{minutes % 60:02d}"

    # -- what you can say -----------------------------------------------------------------

    @intent_handler("how_loud.intent")
    def handle_how_loud(self, message):
        status = self._ask("status")
        if status is None:
            return
        db = status.get("db")
        if db is None:
            self.speak_dialog("nothing_heard")
            return
        self.speak_dialog(next(name for top, name in BANDS if db <= top), {"db": db})
        if not status.get("calibrated") and not self._guess_said:
            self._guess_said = True              # once is enough
            self.speak_dialog("a_guess")

    def _start_by_voice(self, mode, message):
        minutes = self._heard_minutes(message.data.get("utterance", ""))
        if self.start(mode, minutes):
            self.speak_dialog("start_" + mode)
            if minutes:
                self.speak_dialog("for_minutes", {"minutes": self._for_minutes(minutes)})

    def _heard_minutes(self, utterance):
        try:
            from ovos_date_parser import extract_duration
            found = extract_duration(utterance, lang=self.lang)[0]
            return max(1, round(found.total_seconds() / 60)) if found else None
        except Exception as e:                   # a language without it: until told to stop
            self.log.debug(f"no duration in {utterance!r}: {e}")
            return None

    @intent_handler("calm.intent")
    def handle_calm_mode(self, message):
        self._start_by_voice("calm", message)

    @intent_handler("group.intent")
    def handle_group_mode(self, message):
        self._start_by_voice("group", message)

    @intent_handler("silent.intent")
    def handle_silent_mode(self, message):
        self._start_by_voice("silent", message)

    @intent_handler("off.intent")
    def handle_off(self, message):
        self.speak_dialog("stopped" if self.end() else "not_watching")

    @intent_handler("how_did_we_do.intent")
    def handle_how_did_we_do(self, message):
        if not self._seconds:
            self.speak_dialog("not_watched")
        elif not self._times:
            self.speak_dialog("did_well")
        else:
            self.speak_dialog("did_loud_once" if self._times == 1 else "did_loud",
                              {"times": self._times, "percent": round(100 * self._calm_seconds / self._seconds)})

    @intent_handler("evening_on.intent")
    def handle_evening_on(self, message):
        if self._ask("status") is None:
            return
        start = self._heard_time(message.data.get("utterance", ""),
                                 message.data.get("time")) or self._setting("evening_start")
        self._store(evening=True, evening_start=start)
        self._look_at_the_clock()
        self.speak_dialog("evening_on", {"time": self._say_time(start)})

    @intent_handler("evening_off.intent")
    def handle_evening_off(self, message):
        self._store(evening=False)
        self._look_at_the_clock()
        self.speak_dialog("evening_off")

    def _say_time(self, clock):
        minutes = clock_minutes(clock)
        try:
            from ovos_date_parser import nice_time
            at = datetime.datetime(2026, 1, 1, minutes // 60, minutes % 60)
            return nice_time(at, lang=self.lang, use_24hour=self.config_core.get("time_format", "full") != "half",
                             use_ampm=True)
        except Exception as e:
            self.log.debug(f"no words for {clock}: {e}")
            return clock

    @intent_handler("calibrate.intent")
    def handle_calibrate(self, message):
        utterance = message.data.get("utterance", "")
        m = re.search(r"\d{2,3}", utterance)
        db = int(m.group(0)) if m else None
        if db is None:
            try:
                from ovos_number_parser import extract_number
                db = extract_number(utterance, lang=self.lang) or None
            except Exception as e:
                self.log.debug(f"no number in {utterance!r}: {e}")
        if not db:
            self.speak_dialog("calibrate_how")
            return
        answer = self._ask("calibrate", {"db": db})
        if answer is not None:
            self.speak_dialog("calibrate_how" if answer.get("error") else "calibrated", {"db": round(db)})

    def can_stop(self, message=None):
        return self.mode is not None

    def stop(self):
        return self.end()

    # -- the control panel --------------------------------------------------------------------

    def handle_panel_status(self, message):
        status = self._ask("status", quiet=True)
        data = {"listening": status is not None, "watching": bool(self.mode), "evening_now": self.evening,
                "nothing": not self._what()}
        for mode in MODES:
            data["is_" + mode] = self.mode == mode
        if status:
            data.update(db=status.get("db"), guess=status.get("db") is not None and not status.get("calibrated"))
        self.bus.emit(message.response(data))

    def handle_panel_start(self, message):
        mode = message.data.get("mode")
        self.bus.emit(message.response({"started": mode in MODES and self.start(mode)}))

    def handle_panel_stop(self, message):
        self.bus.emit(message.response({"stopped": self.end()}))

    def handle_panel_calibrate(self, message):
        answer = self._ask("calibrate", {"db": message.data.get("db")}, quiet=True)
        if answer is None:
            answer = {"error": "nothing listens to the room on this device"}
        self.bus.emit(message.response(answer))
