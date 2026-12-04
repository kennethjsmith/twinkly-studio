# Twinkly Studio

Play pixel-art GIFs on your **Twinkly** lights (and **Govee Curtain Lights**) from a Mac or from Home Assistant, with
a web page for your GIF library and a tab for each light: its live preview, power, brightness, speed and color.

- **Every light gets a tab.** Twinkly lights on your network are found by themselves, named as in the Twinkly app.
  Pick a tab, then tap a GIF to play it there.
- **Each kind of light gets the GIF its own way**, and the preview draws it that way, at the speed it will really
  play (Twinkly lights top out at 40 fps):
  - **Squares** (a 32x32 panel grid): pixel for pixel.
  - **Dots, strings and other Twinkly lights**: once mapped with the Twinkly app's camera, each light shows the GIF
    where it hangs. Never mapped, the GIF plays as stripes along the string, first light on the left.
  - **Govee curtains**: 20 color bars, one per strand (all the curtain takes over the network).
- Colors are corrected for LEDs (gamma 2.2), so GIFs look the way they do on screen instead of washed out.
- Twinkly lights store what you send, so it keeps playing after you close the page. Curtains are streamed, so they
  play only while Studio runs.
- Add GIFs from the page, or drop them into `library/<category>/`. `samples/` has three original ones to start
  with, including **Ember**, a warm plasma with dark gaps that drift through it.
- Works locally over the lights' own network APIs. No cloud account, no Twinkly app needed after setup.

Not affiliated with Twinkly/Ledworks or Govee. It uses the Twinkly lights' unofficial local API (documented by the
[xled](https://github.com/scrool/xled) project) and Govee's LAN API, which a firmware update could change.

## What you need
- Twinkly lights set up in the Twinkly app, on the same network as Studio. Squares should be laid out as one
  32x32 grid in the app (any arrangement of the squares works as long as the whole is 32x32). Map other lights
  with the app's camera to place GIFs on them properly.
- Optional: Govee Curtain Lights (H70B1) with **LAN Control** turned on in the Govee app, and their address.
- Python 3.12 with Pillow, or Home Assistant OS / Supervised.

## Run it on a Mac (or any computer)
```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m studio.server
```
Then open http://127.0.0.1:8099. On a Mac, the broadcast that finds the lights may leave by the wrong network
interface; if a light doesn't appear, give the address of any one Twinkly light and its whole network is asked:
`TWINKLY_IPS=192.168.1.50 .venv/bin/python -m studio.server`. Curtains: `GOVEE_IPS=192.168.1.60`.

Studio answers only on this computer; set `STUDIO_HOST=0.0.0.0` to open it to your network (there's no login, so
only on a network you trust: anyone on it, and any other account on this computer, can use it). Other websites
can't: requests that change something are taken only from Studio's own page or from a program, and Studio must be
asked by an address, `localhost` or a local name (`something.local`); list any other name you use in
`STUDIO_HOSTNAMES`, comma separated.

Tests: `.venv/bin/python -m unittest`

Command line, one light, no web page:
```sh
TWINKLY_IP=192.168.1.50 .venv/bin/python -m studio.twinkly --help    # info, push, list, on/off, brightness, corner
.venv/bin/python -m studio.twinkly convert some.gif --out sheet.png   # offline: preview what the panels will play
```

## Run it in Home Assistant
It's a Home Assistant local app (add-on):
1. Copy this folder to the `addons` share as `addons/twinkly-studio` (Samba or SSH add-on).
2. **Settings → Apps → App store → ⋮ → Check for updates**, then install **Twinkly Studio** under Local apps.
3. Start it; it appears in the sidebar and finds your Twinkly lights. Its **Configuration** tab has `govee_ips` for
   curtains, and `twinkly_ips` for a Twinkly light that isn't found by itself (both comma separated).

The app shares Home Assistant's network so its broadcast reaches the lights; it answers only Home Assistant's own
sidebar. The GIF library lives in `share/twinkly-studio/library`, so you can also drop GIFs in over Samba; new
samples arrive with updates (one you remove stays removed).

After changing the code, bump `version` in `config.yaml` and add a `CHANGELOG.md` entry, copy the folder again,
and check for updates: Home Assistant only offers an update when the version changes.

## Files
- `studio/twinkly.py`: talks to Twinkly lights, finds them, and converts GIFs; also the command line tool
- `studio/govee.py`: streams to Govee curtains
- `studio/devices.py`: every light behind one interface (status, power, brightness, play, preview)
- `studio/server.py` + `studio/static/index.html`: the web app
- `library/`: your GIFs, one folder per category. Only `samples/` is in git (see `library/README.md`)
- `config.yaml`, `Dockerfile`: the Home Assistant packaging

## Things learned about the lights
- Twinkly lights answer `\x01discover` broadcast on UDP 5555 with their address and name.
- They only delete their NEWEST movie, so Studio tracks the movies it made (`state.json`) and removes only its
  own newest ones. Movies you made in the Twinkly app are left alone.
- A new login kills the old token (Home Assistant's Twinkly integration polls them), so requests log in again
  and retry once on a 401.
- Raw RGB looks washed out on LEDs; gamma 2.2 matches how the Twinkly phone app looks.
- Removing and re-adding the lights in the Twinkly app wipes stored movies.
- Lights never mapped with the Twinkly app's camera report a made-up straight line as their layout
  (`"source": "linear"`); once mapped, the map is stored on the lights themselves.
- Movie names longer than 15 characters are refused.

## License
MIT, see [LICENSE](LICENSE).
