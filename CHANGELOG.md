# Changelog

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
