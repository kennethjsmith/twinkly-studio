# Changelog

## 0.7.3
The Lights app is now called Lume, and Studio calls it that too. Before playing on the curtain, Studio still asks Lume
to stop its Mood drift, at `LUME_URL` (which replaces `LIGHTS_URL`; the default, the same computer's port 8098, is
unchanged).

## 0.7.2
The curtain no longer blinks off for an instant every ten minutes while something plays on it. Studio used to remind
it to keep streaming on a clock, and each reminder blanked it. If the Govee app or a voice assistant changes the
curtain and it stops showing what Studio plays, press play again.

## 0.7.1
Other websites can no longer make Studio do things. There is no login, and a page on any site can make your browser
send requests to an address on your network, so a request that changes something (play, power, brightness, add or
remove a GIF) is now answered only from Studio's own page or from a program such as the Lights app, not from another
site's page. Run on a computer rather than in Home Assistant, Studio also answers only when asked by that computer's
own address or local name (set `STUDIO_HOSTNAMES` for any other name you reach it by).
The curtain's address is no longer built in: `govee_ips` starts empty. A saved setting is kept; if the Curtain tab is
missing after updating, enter the curtain's address under Configuration → `govee_ips` and restart.

## 0.7.0
Patterns for lights in a line. The Dots and the curtain get eight patterns made for them (Pulse, Wave, Flow, Comet,
Sparkle, Candle, Breathe, Glow) in eight palettes (Ruby, Champagne, Ember, Sunset, Ocean, Forest, Ice, Rainbow), with
a live preview; speed, color boost and gamma apply. GIFs are tucked away on those tabs (Show GIFs too), since a
picture has little to say on a line. Playing on the curtain now asks the Lights app to stop its Mood drift first:
two programs streaming at once made the curtain strobe between them.

## 0.6.1
The curtain's tab is back: 0.6.0 renamed its setting to `govee_ips`, so an install that had `govee_ip` lost it.
The old setting is read again and the curtain's address is the default. The tab is called Curtain, with a Govee badge.
Lights that haven't been mapped (the Dots) are drawn the way the Twinkly app draws them: a band of bars across the
middle, one per light, instead of a zigzag of dots.

## 0.6.0
A tab for every light. Twinkly lights are found by themselves and named as in the Twinkly app, so new ones appear
without any setup; Govee curtains are listed in `govee_ips`. Each tab has the light's own preview (pixels for the
Squares, dots where they hang for mapped lights, the string for unmapped ones, bars for a curtain), its power
switch, brightness and the settings its GIF was sent with. Tap a GIF to play it on the selected light. The Send to
menu and the separate off buttons are gone. `twinkly_ip`, `dots_ip` and `govee_ip` are replaced by `twinkly_ips`
(only for a light that isn't found) and `govee_ips`. New sample: Ember, a warm plasma with drifting dark gaps.
The app now shares Home Assistant's network (to find the lights) and answers only Home Assistant's sidebar.

## 0.5.0
Twinkly Dots: set `dots_ip` and GIFs can be sent to the Dots. Each dot shows the GIF's color where it hangs, from the
map made with the Twinkly app's camera; unmapped, the GIF plays as stripes along the string. The movie is stored on
the Dots, so it keeps playing without the app, and only the app's own earlier movie is replaced. A Dots off / Dots on
button switches them.

## 0.4.0
Mood lights and Adaptive lamps moved out to the new Lights app, which now runs the lamps, the curtain's mood drift
and the evening schedule. Twinkly Studio is back to GIFs: the panels, and the curtain as 20 color bars. The
`mood_lamps`, `adaptive_lamps` and `wind_down` settings and the UDP port are gone. A GIF sent to the curtain now
restarts streaming each time, so it shows even after the Govee app or Google has taken the curtain over.

## 0.3.0
Adaptive lamps: a new button makes the Govee lamps follow the evening. They come on warm white 45 minutes before
sunset and brighten as daylight goes, turn yellow half an hour after sunset, drift to orange, and are dim red an hour
after `wind_down` (22:30 unless you change it). Sunset comes from the home's location in Home Assistant. A lamp you
change yourself (Govee app, Mood lights) is left alone until the next evening; tap the button to take it back sooner.
Uses the `mood_lamps` unless `adaptive_lamps` is set. The Mood lights button now also shows with lamps but no curtain.

## 0.2.0
Govee Curtain Lights (H70B1): set `govee_ip` and GIFs can be sent to the curtain as 20 color bars, one per strand
(that is all the curtain accepts over the network). New Mood lights button: a slow, warm, dim drift on the curtain,
and any lamps listed in `mood_lamps` turn red at 30%. The curtain is streamed live, so it plays while the app runs.

## 0.1.2
Ready to share: the panels' address is no longer built in. Set it once in the app's Configuration tab
(an existing install keeps the address it has). Run on a Mac, the app now answers only that Mac.
The GIF library isn't bundled any more (the GIFs are other artists' work); two original sample GIFs are.

## 0.1.1
Removed the redundant Apply settings button: the sliders and Fit menu already apply as soon as you change them.

## 0.1.0
First version. A web page inside Home Assistant (sidebar: Twinkly Studio) with your GIF library:
tap a GIF to send it to the Twinkly panels, plus power, brightness, speed and color boost, and an Add GIF button.
GIFs are corrected for LEDs (gamma) so colors look right, not washed out.
The preview at the top plays at the speed the panels will use and updates live as you drag the sliders; the speed slider says when a GIF has hit the panels' 40 fps limit.
