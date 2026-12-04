# Twinkly Studio

Push pixel-art GIFs to a set of **Twinkly Squares** panels (a 32x32 LED grid) from a Mac or from Home Assistant,
with a web page for your GIF library, power, brightness, speed and color.

- Tap a GIF to send it to the panels. The preview plays at the speed the panels will really use and updates as
  you drag the sliders (the panels top out at 40 fps, and the speed slider says when a GIF hits that).
- Colors are corrected for LEDs (gamma 2.2), so GIFs look the way they do on screen instead of washed out.
- Add GIFs from the page, or drop them into `library/<category>/`.
- Works locally over the panels' own HTTP API. No cloud account, no Twinkly app needed after setup.

Not affiliated with Twinkly or Ledworks. It uses the panels' unofficial local API (documented by the
[xled](https://github.com/scrool/xled) project), which a firmware update could change.

## Twinkly Dots (optional)
Set `DOTS_IP` (Mac) or `dots_ip` (Home Assistant) to a set of Twinkly Dots, and **Send to** offers them. Map them
first with the Twinkly app's camera (the device, then Mapping): each dot then shows the GIF's color where it hangs,
with the GIF stretched over the area the dots cover. Unmapped, a GIF plays as stripes along the string (dot 1 is
the left edge, the last dot the right). The GIF is stored on the Dots like it is on the panels, so it keeps playing
without this app. **Dots off** / **Dots on** switches them. Any other mapped Twinkly lights work the same way.

## Govee curtain (optional)
Set `GOVEE_IP` (Mac) or `govee_ip` (Home Assistant) to a Govee Curtain Lights V1 (H70B1) with **LAN Control** turned
on in the Govee app. A **Send to** menu then lets a tapped GIF go to the curtain. Over the network the curtain takes
only 20 colors, one per strand, so GIFs play as 20 vertical color bars: good for color washes, not pixel art.
Frames are streamed live, so the curtain plays only while this app is running.

## What you need
- Twinkly Squares set up as one 32x32 layout in the Twinkly app (the app maps LEDs from the panels' own
  layout, so any arrangement of the squares works as long as the whole is 32x32).
- The panels' IP address (in the Twinkly app's device settings, or your router's device list). A DHCP
  reservation keeps it from changing.
- Python 3.12 with Pillow, or Home Assistant OS / Supervised.

## Run it on a Mac (or any computer)
```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
TWINKLY_IP=192.168.1.50 .venv/bin/python -m studio.server     # your panels' address
```
Then open http://127.0.0.1:8099. It answers only on this computer; set `STUDIO_HOST=0.0.0.0` to open it to
your network (there's no login, so only on a network you trust).

Command line, no web page:
```sh
TWINKLY_IP=192.168.1.50 .venv/bin/python -m studio.twinkly --help    # info, push, list, on/off, brightness, corner
.venv/bin/python -m studio.twinkly convert some.gif --out sheet.png   # offline: preview what the panels will play
```

## Run it in Home Assistant
It's a Home Assistant local app (add-on):
1. Copy this folder to the `addons` share as `addons/twinkly-studio` (Samba or SSH add-on).
2. **Settings → Apps → App store → ⋮ → Check for updates**, then install **Twinkly Studio** under Local apps.
3. In its **Configuration** tab, set `twinkly_ip`. Start it; it appears in the sidebar.

The GIF library lives in `share/twinkly-studio/library`, so you can also drop GIFs in over Samba.
After changing the code, bump `version` in `config.yaml` and add a `CHANGELOG.md` entry, copy the folder again,
and check for updates: Home Assistant only offers an update when the version changes.

## Files
- `studio/twinkly.py`: talks to the panels and Dots and converts GIFs; also the command line tool
- `studio/server.py` + `studio/static/index.html`: the web app
- `library/`: your GIFs, one folder per category. Only `samples/` is in git (see `library/README.md`)
- `config.yaml`, `Dockerfile`: the Home Assistant packaging

## Things learned about the panels
- They only delete their NEWEST movie, so the app tracks the movies it made (`state.json`) and removes only its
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
