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
