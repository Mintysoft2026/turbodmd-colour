# TurboDMD Colour wishlist

Features Paul has asked for, to go into a future version. Each new version goes up by 0.1
(1.0.0, then 1.1.0, 1.2.0 ...).

## Next version (1.1.0)

- **Show logo button**: a "Show logo" button in the Tests section of the Home page (next to Colour
  test, All red, etc.) that shows the TurboDMD Colour logo on the panel for 30 seconds, then goes back
  to what it was showing. (Paul, 16 Dec 2026)
- **Bigger web logo**: the TurboDMD Colour logo centred at the top of every web page, about 80% of
  the screen width (menu below it). (Paul, 16 Dec 2026)
- **Remove the Scoreboard**: take the Scoreboard page and menu item out of the web pages (and its
  guest page and Home Assistant entities); Paul won't use it. (Paul, 16 Dec 2026)
- **Home Assistant fix** (ready on branch `claude/project-thread-7cp1oo`): use `def_ent_id` instead
  of `obj_id` (Home Assistant dropped object_id in 2026.4) and remove `stat_tpl` from the light.
  Tested OK against Home Assistant 2026.12.2. Merge it into 1.1.0.
- **Home Assistant: animation list**: "Play animation" becomes a drop-down of the GIFs actually on the
  board, updated when the animations change. (Paul, 17 Dec 2026)
- **Home Assistant: clock colour light**: stop offering an off switch (or make off mean "back to the
  default colour"). (Paul, 17 Dec 2026)
- **Free screen mode**: alongside the Vestaboard grid, use the whole 128x32 panel:
  - "Screen text" control: mixed-case text sized to fit (1 big line, 2-3 medium, or 4 small),
    wrapping, scrolling only if it still doesn't fit.
  - "Picture" control: an image (MQTT payload or a web address) scaled to 128x32.
  - The existing "Message" stays as the Vestaboard grid, so MintyServer messages look the same on
    every board. Test with the fake Home Assistant and real Home Assistant. (Paul, 17 Dec 2026)
