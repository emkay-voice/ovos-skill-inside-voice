# <img src='https://raw.githubusercontent.com/emkay-voice/ovos-skill-inside-voice/main/icon.png' card_color='#3949AB' width='50' height='50' style='vertical-align:bottom'/> Inside Voice

How loud are we? Ask how many decibels it is, or let it keep an eye on the noise – in a class, or at home in the evening – and say kindly when we should keep it down a little. Made for [Emkay](https://emkay.ai), works on any OpenVoiceOS.

[![Build](https://github.com/emkay-voice/ovos-skill-inside-voice/actions/workflows/publish.yml/badge.svg)](https://github.com/emkay-voice/ovos-skill-inside-voice/actions/workflows/publish.yml)
[![PyPI version](https://img.shields.io/pypi/v/ovos-skill-inside-voice.svg)](https://pypi.org/project/ovos-skill-inside-voice/)

![The meter on the screen: calm, nearly too loud, too loud](https://raw.githubusercontent.com/emkay-voice/ovos-skill-inside-voice/main/docs/meter.png)

## Examples

- "How loud are we?" – *"About 60 decibels. That's like ordinary talk."*
- "Keep an eye on the noise"
- "Use inside voices for ten minutes"
- "It is group work now"
- "Silent work for ten minutes"
- "Have we been quiet?" – *"It got too loud 2 times, and it was calm 87 percent of the time."*
- "Use inside voices after 8" – every evening
- "Stop watching the noise"
- "Calibrate the noise meter to 55 decibels"

## How it works

**It only hears how loud it is.** [ovos-audio-transformer-plugin-noise-level](https://github.com/emkay-voice/ovos-audio-transformer-plugin-noise-level) turns the room's sound into one number on the device and drops the sound. Nothing is recorded, kept or sent, and it can't tell who is talking – so it says *we*, never a name.

**Kindly, one step at a time.** When it has been too loud for three seconds, the face shows it. After eight seconds comes a soft *"shh"*, and after eighteen it says so: *"I think we should keep it down a little."* Then it waits a while before it says it again. A door that slams doesn't count, and neither does its own voice or music it plays.

**In a class.** There are three ways to work, each with its own limit:

| | Too loud over |
|---|---|
| Inside voices | 62 dB |
| Group work | 70 dB |
| Silent work | 48 dB |

While it keeps an eye on the noise, a meter on the screen shows how it goes. Say for how long, and it tells you when the time is up.

**At home, every evening.** *"Use inside voices after 8"* and it keeps an eye on the noise from 20:00 to 07:00. At home it only makes a face, unless you choose otherwise: in the middle of a quarrel, a remark from the shelf can make it worse. Without a screen it is a soft *"shh"*.

## Are the decibels right?

They are a guess until you calibrate it: no device knows how sensitive its own microphone is, so it takes the quietest it has heard for a quiet room (35 dB) and counts from there. Hold a sound level meter – or a phone app that is one – next to the device while the room sounds the same for half a minute, and say what it shows: *"calibrate the noise meter to 55 decibels"*.

It is a friendly helper, not a measuring instrument: don't use it to decide whether a noise is harmful.

## Settings

In the control panel, on its own page *Inside Voice*: the limits, how far it goes when it gets too loud (the face only, then "shh", then words), the meter on the screen, the evening's hours, and calibrating. You can start and stop it there too.

## Without the control panel

The settings are in `~/.config/mycroft/skills/ovos-skill-inside-voice.emkay-voice/settings.json`:

| Setting | Default | What it does |
|---|---|---|
| `limit_calm` | `62` | Inside voices: too loud over this many dB. Ordinary talk is about 60, a quiet library about 45 |
| `limit_group` | `70` | Group work: too loud over this many dB |
| `limit_silent` | `48` | Silent work: too loud over this many dB |
| `reaction` | `"voice"` | `"face"`: show it on the face only. `"sound"`: the face, then a soft "shh". `"voice"`: the face, "shh", then words |
| `meter` | `true` | Show the meter on the screen |
| `evening` | `false` | Keep an eye on the noise in the evening |
| `evening_start` | `"20:00"` | When the evening begins |
| `evening_end` | `"07:00"` | When it ends |
| `limit_evening` | `60` | The evening: too loud over this many dB |
| `evening_reaction` | `"face"` | The same as `reaction`, in the evening. Without a screen, `"face"` is a soft "shh" |

For example, to keep an eye on the noise in the evening:

```json
{
  "evening": true,
  "evening_start": "19:30"
}
```

OpenVoiceOS makes the file the first time the skill runs: add your lines inside its `{ }` and keep
the rest. Changes work at once.

## Install

```bash
pip install ovos-skill-inside-voice
```

This also installs the plugin that listens, but OVOS only runs it once it is named in `mycroft.conf`:

```json
{
  "audio_transformers": {
    "ovos-audio-transformer-plugin-noise-level": {}
  }
}
```

(On an older OpenVoiceOS the section belongs inside `"listener"`.)

Without it the skill says that it isn't listening to the room.

## Languages

All of Emkay's: Basque, Catalan, Danish, Dutch, English, French, Galician, German, Italian, Norwegian, Portuguese (Portugal and Brazil), Spanish and Swedish. All but Danish and English are machine translated, and corrections are very welcome.

## Category

**Daily**

## Tags

#noise #decibel #classroom #school #family

## Questions and ideas

Ask, share an idea or show what you made in [Store & Skills](https://github.com/orgs/emkay-voice/discussions/categories/store-skills) in Emkay's discussions – reading needs no account. Something that doesn't work goes in this repo's [issues](https://github.com/emkay-voice/ovos-skill-inside-voice/issues).

## License

Apache-2.0. Made by [emkay-voice](https://github.com/emkay-voice), maintained by Andreas Lorensen.
