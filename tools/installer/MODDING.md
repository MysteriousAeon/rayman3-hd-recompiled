# Making mods for Rayman 3 HD Recompiled 1.8.0

A mod changes what the game reads, never the game files on disk: when the game starts, the enabled mods are checked
and laid over the game's data in memory. Turning a mod off (Settings > Mods) gives the original game back at the next
start. A mod is **data only**: a `mod.json` file plus PNG pictures. Nothing in a mod is ever run.

The commands below use the Python that comes with the game. Open a command prompt in the installation folder
(the folder with `app\`, `bin\`, `data\`) and type them as shown. `--home .` means "this installation".

## Game language and translation mods

The Settings app has a **Game language** choice, separate from **Settings language**.
It selects shipped game text, subtitles and voices for the next game launch.
**The current Turkish, Brazilian Portuguese, and Polish translation mods need Game language = English:** they replace the
English text and subtitle entries. Choosing another native language does not translate that language's entries
with these mods. For native languages, disable conflicting translation mods yourself on the Mods page.
Nothing automatically disables, removes or changes a mod. Settings language affects only the PC Settings app.

## What a mod can change

| Kind (`type`) | What it changes | How it is matched |
|---|---|---|
| `texture` | one picture of the game (a bundle entry such as `menu\mnu_jard.dds`) | entry name; your PNG must have the entry's exact size, or a larger `hires` picture 2, 4 or 8 times that size (see below) |
| `text` | one string of the game's text (menus, dialogue, item names) | its place in `GAMEDATAbin/fix.lvl` (offset) and a hash of the original string |
| `glyph` | adds one character the game's font does not have, such as ğ, ą, č, ő, „ or ; | the character; composed from the font's own glyphs, small accents or PNG layers (see "Letters the font does not have") |
| `glyph-release` | gives up accented letters no English text uses, to make room for more glyphs | the letters |
| `subtitle` | the text of one cutscene subtitle | `vs.<language>.<movie>.<cue>` and a hash of the original cue |

Experimental gameplay-changing overrides: `script-constant`,
`macro-constant`, `designer-default`, `actor-position` and `waypoint-position`: one number inside an existing behaviour script, macro or
actor's starting values, or an existing actor's starting position, in a level (see "Script constants" below).

Not supported, and not to be expected from this port today: **models, animations, sounds and music, level geometry,
new, removed or rotated actors, new or longer scripts, any other script change, new files**, executable code of any kind, and
automatic conversion of arbitrary PC mods. Subtitle timing, order and the number of cues are the game's own and
cannot change.

## Your first mod in four steps

1. **Make a working example** (a striped test pattern with an arrow pointing up on one menu texture):

       app\python\python.exe app\tools\r3hd_modkit.py --home . template my_mod

   Add `--find "Resume Game" --text "Play On"` to also change one menu text.
2. **Edit `my_mod\mod.json`**: give it your own `id` (lower case: `a-z 0-9 . _ -`, for example
   `yourname.blue-menu`), `name`, `version`, `description`, `authors` and `license`. Replace
   `my_mod\textures\test_pattern.png` with your picture: **same width and height**, PNG, any colour type.
3. **Check and pack it**:

       app\python\python.exe app\tools\r3hd_modkit.py --home . pack my_mod my_mod.zip

   `pack` validates everything against your game files first and writes nothing if a check fails; the message says
   what to fix. `r3hd_modkit.py --home . check my_mod.zip` checks a .zip someone gave you.
4. **Install it**: Settings > Mods > Install .zip, choose `my_mod.zip`, and start the game.

## mod.json

```json
{
  "format": 1,
  "id": "yourname.blue-menu",
  "name": "Blue menu",
  "version": "1.0.0",
  "description": "What the mod does, in a sentence or two.",
  "authors": ["Your name"],
  "license": "CC0-1.0",
  "target": {"title_id": "5841123F", "releases": ["x360-xbla-5841123F-v1"], "min_port_version": "0.36.0"},
  "requires": [],
  "conflicts": [],
  "overrides": [
    {"type": "texture", "entry": "menu\\mnu_jard.dds", "bundles": ["GAMEDATAbin/fix"], "image": "textures/menu.png"},
    {"type": "text", "file": "GAMEDATAbin/fix.lvl", "offset": 123456, "slot_sha256": "<64 hex digits>", "text": "Play On"}
  ]
}
```

- `format` is 1. `id` is the mod's identity: a later version with the same `id` replaces the installed one in place
  (its on / off state and its place in the list stay). Keep it stable across your releases.
- `version` looks like `1.0.0` (an optional suffix such as `-beta` is allowed; versions compare by their numbers).
- `target` must name Rayman 3 HD for Xbox 360 as shown; `min_port_version` is the oldest version of this port your
  mod needs (0.36.0 is fine for everything described here except where a section says otherwise).
- `requires` / `conflicts` list other mods' `id`s. A character the game's font does not have needs a `glyph` for it in
  the same mod or in a mod it `requires`, for every `text` and `subtitle` that uses it.
- Allowed files: `.json`, `.png`, `.txt`, `.md`. Limits: 2,048 files, 64 MB per file, 256 MB in all, 4,096
  overrides, pictures up to 4096 x 4096.

### Finding what to change

    app\python\python.exe app\tools\r3hd_mods.py --home . texture-info "menu\mnu_jard.dds"
    app\python\python.exe app\tools\r3hd_mods.py --home . texture-export "menu\mnu_jard.dds" original.png
    app\python\python.exe app\tools\r3hd_mods.py --home . text-find "Resume Game"

`texture-info` gives the bundles that hold an entry with its size and format; `texture-export` writes the entry
upright as a PNG to paint over (it comes from your own game files: do not publish it). `text-find` gives the
`offset` and `slot_sha256` of a string. Entry names follow the original PC game's texture paths (`charact\rayman.dds`
for `charact/rayman.gf`).

### Textures

Your PNG must be the entry's exact size. It is encoded into the entry's own format (DXT1 or DXT5) with all its mip
levels. Transparency: DXT5 entries keep your alpha; DXT1 entries have only on/off transparency. `bundles` is
`"all"` (every level that holds the entry) or a list such as `["GAMEDATAbin/fix"]`.

### Larger textures (`hires`)

A `texture` override can also carry a **larger picture** that the renderer draws instead of the game's texture,
without changing the game's own data. It must be exactly **2, 4 or 8 times** the entry's size on both sides
(`texture-info` gives the size; a 1024x1024 entry takes 2048x2048, 4096x4096 or 8192x8192) and at most 8192 a side:

    { "type": "texture", "entry": "menu\\mnu_jard.dds", "hires": "textures/mnu_jard_4x.png" }

**Using such a mod** needs nothing else: install it like any mod (Settings > Mods > Install .zip, or Install folder
for a folder), tick it, and start the game. Untick or remove it and the next start draws the game's own textures again;
with no enabled mod that has larger textures, the feature is completely off. The order of the mods decides as for
everything else (below). There is no setting to turn on and no environment variable to set.

- `hires` is a `.png` (any colour type; drawn upright, like `texture-export` writes it) or a `.dds` in BC1 / DXT1,
  BC2 / DXT3, BC3 / DXT5 or uncompressed RGBA8 / BGRA8, UNORM, with or without its own mip levels. sRGB DDS formats
  and BC7 are refused: save as the plain UNORM variant. A DDS is used as it is (its own compression and mips); a
  PNG is reduced into all its mip levels when the game starts and compressed into the entry's family (BC1 for DXT1
  entries, BC3 for DXT5 entries). Add `"hires_compress": false` to keep a PNG uncompressed (sharper, four to eight
  times the video memory).
- `image` is optional with `hires`. Without `image` the game keeps its own texture wherever the larger picture is
  not used; with both, `image` (exact size) is what the game itself holds and `hires` is what is drawn.
- A larger texture is matched by the **exact bytes** the game loads for the entry (after the exact-size `image`
  overrides of every enabled mod). The same picture in several levels is replaced everywhere at once. If the
  bytes differ (another mod of higher priority changes the same entry, a different game release), the game's
  texture is shown and nothing else changes.
- **Same pixels, other names.** Ten pairs of differently named textures hold exactly the same pixels in the game
  (for example `factory\fac_wbridge.dds` and `wood\wood_bridge.dds`). One picture then serves both; the mod list
  says so (`this picture replaces it too`), and if a mod gives both names a picture, the first one is used for both.
- **One name, several pictures.** 50 names have different pictures in different levels (mostly light maps such as
  `l5.dds`). A `hires` for such a name is drawn on every version and the mod list warns; add `"bundles"` (as
  `texture-info` lists them) to address one version. `r3hd_texpack.py export` writes one file per version.
- **HD+ corrections.** Pages the port corrects as it reads them keep their correction on the larger picture, applied
  once: with Correct Texture Orientation on, the corrected pages draw the picture mirrored like the page; with
  Restore Power-Up Canister Colors or Restore Out-of-Range Lock-On Color on, the canister beams and rings and the far
  lock-on ring draw it with the same colour restoration. Nothing to do as an author: draw the picture like the
  game's own page (`texture-export`). A colour restoration needs a PNG or an uncompressed DDS; a block-compressed
  DDS of those pages is shown only with the setting off (the mod list says so). The crown cut-out changes a
  material, not the picture, and works unchanged. With PlayStation button prompts on, the prompt pages show the
  PlayStation artwork, never a larger Xbox picture. If a mod's exact-size `image` changes such a page, the mod's
  bytes win, as without larger textures.
- **No unique record.** A few textures (4 names) have a bundle whose level has no unique texture record. A `hires`
  without `image` skips such bundles (the mod list names them); the same pixels anywhere else are still replaced.
- Priority as for everything else: for each entry, the highest enabled mod that overrides it decides. A lower mod's
  `hires` of the same entry is listed as covered.
- Pictures are prepared in the background while the game runs; until one is ready (usually well under a second) the
  game's own texture is shown. A picture that is missing, has changed since the mod was installed, cannot be read
  or does not fit the video-memory budget (1 GB by default) is skipped with a line in the session log, and the
  game's texture stays. The log of a session started with `-Diagnostics detailed` also lists the identity of every
  texture the game loads (`G6P202 seen fmt=... w=... h=... hash=...`).
- Not replaced: textures the game renders at run time, non-DXT, signed, cube and volume textures. Larger textures
  work on Windows (D3D12) and Linux (Vulkan). A shader that picks a mip level itself (rather than from the screen size) samples the larger picture one to three levels sharper.
- Limits: 64 MB per file and 256 MB per mod package, as for every mod file (a BC3 DDS of 4096x4096 with its mips
  is about 21 MB; an 8192x8192 BC1 is about 45 MB; an 8192x8192 BC3 does not fit: use BC1, a PNG or a smaller
  scale). A larger set is several mods: `r3hd_texpack.py build` splits it for you (below). All enabled mods together
  may list up to 4,096 larger textures (the whole game has about 2,260 different textures).
- **If a larger texture does not appear:** the Mods page lists for each mod how many larger textures it has and its
  notes (covered by a mod above it, shared pixels, versions, HD+ corrections, skipped bundles). A mod that does not
  fit at all is left out with the reason. Each game session writes `sessions\<date-time>\` (see README.txt): its
  log has a `G6P202 texture_replace=on|off|refused` line, a `G6P202 failed ... reason=...` line for every picture
  that could not be used (for example `file_size_changed`, `png_decode`, `larger_than_budget`), and a final
  `G6P202 stats` line with how many were ready, failed, refused for the budget and evicted. In every one of these
  cases the game's own texture is drawn and the game goes on.
- Video memory: a 4x replacement of a 1024x1024 texture takes about 21 MB compressed (85 MB uncompressed); the
  renderer keeps at most the budget's worth. When a new picture needs room, pictures that have not been drawn for
  about fifteen seconds (an earlier level's) are let go, least recently drawn first, only as many as needed, and prepared again if they are needed
  later; until a picture fits, the game's own texture is shown. A level that alone needs more than the budget shows
  the pictures that fit and the game's textures for the rest.

### Larger-texture packs (`r3hd_texpack.py`)

No per-texture mapping is needed. Export the game's textures under their own names, enlarge or redraw them with any
tool, and let the pack tool make the mods:

    app\python\python.exe app\tools\r3hd_texpack.py --home . export my_pack
    app\python\python.exe app\tools\r3hd_texpack.py --home . export my_pack --bundles intro_10_2,menumap_2

1. `export` writes `my_pack\<dir>\<name>.png` for every texture (about 1,460 names; `--bundles` limits it to some
   levels, `--names wood\` to some folders) and `my_pack\textures.json`. A name with different pictures in different
   levels gets one file per version, `<name>__<bundle>.png`. These pictures come from your game: keep them private.
2. Enlarge the pictures by exactly 2, 4 or 8 (any upscaler or paint program), keeping their paths. A `.dds` with the
   same name may replace a `.png`. Leave out or keep unchanged the ones you do not enlarge.
3. Build:

       app\python\python.exe app\tools\r3hd_texpack.py --home . build my_pack my_mods --id my.pack --name "My pack"

   It writes ready mods to `my_mods` (`my.pack`, or `my.pack.part1`, `my.pack.part2`, ... when the pack is larger
   than one mod may be; they never overlap, enable them all) and `my_mods\report.json`, which lists every picture
   it left out and why (not an exact multiple, unreadable, too large for a mod file, no such texture).
4. Install each folder (Settings > Mods > Install folder, or `r3hd_mods.py import my_mods\my.pack --enable`). The Mods page shows
   how many larger textures each mod has and its notes (shared pixels, versions, HD+ corrections).

Pictures upscaled from the PC release's textures (`r3hd_pcmod.py convert --hires`, below) work the same way when
they are exact multiples of the Xbox 360 textures; most PC textures are half the Xbox 360 size, so a 4x PC upscale is
a 2x larger texture here.

### Texts

The `text` replaces the string at `offset` if the string there still has the hash `slot_sha256` (so a mod made for a
different game file is refused, not misapplied). A text may be longer than the original if the mod's other text
overrides free enough room; when it does not fit, validation says by how many bytes to shorten. The game's font has
no `; < > { }` and no `…`; a `glyph` can add them.

### Letters the font does not have

The font already has the English letters and these: `¡ © ® ° ² ¼ ½ ¿ À Á Â Ã Ä Æ Ç È É Ê Ë Ì Í Î Ï Ñ Ò Ó Ô Õ Ö Ù Ú Û Ü Ý ß`
and their small letters except `ý`, and `ÿ`. Any other single character can be added with a `glyph`. Characters
other than `ğ Ğ ş Ş ı İ … Œ œ` need `"min_port_version": "1.8.0"`; older versions refuse the mod, they never show
wrong letters.

For Latin letters with one accent, stroke or tail, and for `„ ” ; – —`, a tool writes the overrides:

    app\python\python.exe app\tools\r3hd_modkit.py --home . glyphs "ąćęłńśźżĄĆĘŁŃŚŹŻ„”" polish.json --release "ÿãîñêâäÚßÝÑÊÛÜ"

Copy the list in `polish.json` into your mod's `overrides`. It names parts of the person's own font by position and
holds no picture of the game, so you may publish it. You can change sizes and positions, or draw a letter yourself:

```json
{"type": "glyph", "char": "Ж", "width": 30, "height": 30, "descent": 0,
 "layers": [{"image": "textures/zhe.png", "x": 0, "y": 0}]}
```

- Write texts with the real characters. You never choose or see the game's internal codes, and you do not need to
  repaint the font picture or put your letters in place of others.
- `char` is one character. Type accented letters as one character (Unicode NFC), not a letter and a separate accent.
- **Room is the limit.** The font is one picture of 512 x 512 that cannot grow. About 9 capital letters or 20 small
  ones fit beside the game's own. `glyph-release` makes more room: `{"type": "glyph-release", "chars": "ÿãîñ"}`
  gives up letters you name, up to about 38 capitals or 76 small letters in all. Only letters that no English text of
  the game uses can be released: `¡ ½ ¿ À Á Â Ã Ä Æ Ç È Ê Ë Ì Í Î Ï Ñ Ò Ó Ô Õ Ö Ù Ú Û Ü Ý ß â ã ä æ ê ì í î ï ñ ò ó õ ö ù û ü ÿ`.
  Keep the ones your language needs. When the glyphs do not fit, validation names the letters left over.
- Released letters are gone for every text. Your mod can then be used only with Game language = English, and a mod
  whose texts show a released letter is not applied together with yours (the lower one is refused, with the reason).
- At most 57 characters outside Windows-1252, plus one for each released letter (the game's text has one byte per
  character).
- One font mod at a time: every mod with glyphs changes the same picture, so the highest one applies and the others
  are refused. Put all your letters in one mod; other mods can `requires` it.
- **Not possible:** scripts whose letters join or change shape by their neighbours (Arabic, Devanagari), writing from
  right to left (Hebrew, Arabic), accents typed as separate characters, and alphabets with more letters than fit
  (Chinese, Japanese, Korean). Cyrillic and Greek have no ready letters; the ones that look like Latin letters can be
  written with those, and the others drawn as PNG layers, as far as the room allows.

### Font pictures and PlayStation button prompts

The button pictures in the game's texts are in the font picture too (`texts\typoray3.dds`). When the player chooses
PlayStation prompts, they are drawn over the button pictures of your version of the page at the start of the game;
everything else on the page stays yours. No list of known mods is involved, and players merge nothing. It works when:

- the nine button pictures are the game's own. Saving the page again as a PNG is fine; painting over one is not.
- moved button pictures are still whole and their records (the button font in `fix.lvl`) moved with them.
- the page has the game's size (a mod cannot change that anyway), and there is no larger `hires` picture of the same page.

If one of these is not so, your page stays as it is and the Xbox pictures are shown; the launcher's
output says `existing artwork retained`, with the names of the pages. The same holds for the menu's button page `menu\mnu_xb512_en.dds`.

### Script constants (experimental)

The game's actors run behaviour scripts stored in each level file. A `script-constant` changes **one number** in
such a script: an `int` (whole number, -2147483648 to 2147483647) or a `real` (32-bit decimal). Nothing else in a
script can change: not its structure, conditions, function calls, references to actors or other data, and nothing
can be added. List a level's behaviours, then one behaviour's scripts and numbers:

    app\python\python.exe app\tools\r3hd_mods.py --home . script-info intro_10
    app\python\python.exe app\tools\r3hd_mods.py --home . script-info intro_10 --behavior FlyMvt

```json
{"type": "script-constant", "level": "intro_10",
 "behavior": "<the full behaviour name from script-info>", "script": 0, "node": 16,
 "script_sha256": "<64 hex digits from script-info>", "kind": "real", "value": 0.25}
```

- `level` is a level folder name (`intro_10`) or `fix` (data shared by every level). `script` and `node` are the
  indexes script-info prints; `kind` must be the node's own kind; `script_sha256` ties the edit to exactly that
  script, so a mod for different game data is refused, not misapplied.
- The number is written in place: the level file keeps its size. A mod's script constants apply together; if a
  higher mod changes one of the same numbers, the lower mod is left out as a whole (no half-applied logic).
- **This changes game logic.** The tool checks the form, not what the number means: a wrong value can make a level
  impossible, crash the game or break progression. The meaning of a number comes from your own testing. A change in
  a level is not progression in a save; test such mods on a copy of your profile.
- A mod with a `script-constant` is marked **[changes game logic]** in Settings > Mods, with a warning in its
  details. While such a mod is applied, **the game awards no new achievements** (the ones you already have are kept;
  an achievement the game tries to award meanwhile is not recorded and may need to be earned again with the mod off).
  Saving is not changed: progress saved while such a mod is on is ordinary save data and may depend on the mod. Back
  up your saves before you use one. A port older than this feature refuses a plan with such a mod as a whole.
- **Constants in macros** (development prototype, D-226): many numbers sit in a model's *macros*, small unnamed
  scripts its behaviours call. `script-info LEVEL --model TEXT` lists the macros of the models whose first behaviour
  contains TEXT, with each macro's index, `script_sha256` and numbers, or why it cannot be changed. Override:
  `{"type": "macro-constant", "level": "intro_10", "model": "<the model's full first-behaviour name>", "macro": 3,
  "node": 34, "script_sha256": "...", "kind": "int", "value": 60}`. Refused: macros of `fix`, empty macros, and
  macros used by anything but their own model. The same warnings, achievement rule and priority apply.
- **Designer-variable starting values** (development prototype, D-227): each actor placed in a level keeps its
  own starting values for its model's numbered *designer variables*. The same `script-info LEVEL --model TEXT`
  lists, per instance of the model in that level file (counted from 0 in file order), its `initial_sha256` and the
  variables that can change: `bool` (0 or 1), `byte` (0 to 127), `int`, `real`. Override:
  `{"type": "designer-default", "level": "intro_10", "model": "<the model's full first-behaviour name>",
  "instance": 0, "variable": 5, "initial_sha256": "...", "kind": "byte", "value": 6}`. Refused: `fix`, vectors,
  references to actors, waypoints, texts and every other type, and instances whose values are shared with or
  referenced from other data. A starting value only matters if the actor's scripts read it before they set it
  themselves; many scripts set their variables when the actor starts. The same warnings, achievement rule and
  priority apply.
- **Actor starting positions** (development prototype, D-228): `script-info LEVEL --model TEXT` also lists, per
  actor of the model placed in that level file (counted from 0 in file order), its `matrix_sha256`, matrix type and
  position. Override: `{"type": "actor-position", "level": "intro_10", "model": "<the model's full first-behaviour
  name>", "instance": 0, "matrix_sha256": "...", "position": [19.1, -13.56, -34.58]}`. Only the position moves;
  rotation and scale stay. Refused: `fix`, actors without a usable matrix, matrices shared with or referenced
  from other data, and (D-229) actors whose model's scripts set their position themselves: a moved bridge, for
  example, went straight back to its anchor (E-462). Other actors may still be moved by their own scripts later
  (along paths, onto waypoints): a new starting position matters only for actors that stay where they are placed.
  Whether a moved actor's collision moves with it has not been shown. Moving an actor into a wall, out of reach or
  out of its area can break the level. The same warnings, achievement rule and priority apply.
- **Waypoint positions** (development prototype, D-231): moving actors such as the `intro_10` flight follow a graph
  of waypoints that one of their designer variables names. `script-info LEVEL --model TEXT` lists, per graph
  variable of each actor, every node's `waypoint_sha256`, position and radius, or why it cannot move. Override:
  `{"type": "waypoint-position", "level": "intro_10", "model": "<the model's full first-behaviour name>",
  "instance": 0, "variable": 0, "node": 13, "waypoint_sha256": "...", "position": [25.08, -34.13, -40.1]}`. Only the
  position moves (radius and flags stay); nodes and connections cannot be added, removed or rewired. Refused: `fix`,
  graphs another actor or other data also uses, and waypoints shared between nodes or referenced from elsewhere. A
  moved waypoint can send an actor through walls or out of reach; nothing checks the level geometry. The same
  warnings, achievement rule and priority apply.
- Tested so far: one edit read back from the running game (E-455), the flight's starting speed in `intro_10`
  (E-456), its loop-arc speed in a macro (E-459), its starting lum count (E-460), the position of one lum
  (E-461) and one waypoint of its route (E-464) changed in hidden test runs.
  Treat every script mod as something to try in the game before you share it. `script-info` output comes from
  your game files: do not publish it.

### Achievement names (optional)

A mod may also carry `achievements/achievements.json` beside `mod.json`: the names and descriptions the Achievements
window and the unlock notice show. It is display text only: achievement ids, unlock rules, scores and your progress
never change, and the game itself keeps reading the original English.

```json
{"format": 1, "kind": "r3hd-achievement-text", "title_id": "5841123F", "language": "tr",
 "strings": [{"id": 9, "field": "label", "source_sha256": "<SHA-256 of the English text>", "text": "..."}]}
```

`field` is `label`, `description` or `unachieved` (the text shown while locked; leave it out when it is the same as
the description). An entry is shown only while `source_sha256` matches the game's English; an empty `text`, a
changed English or a mod that is turned off shows the English. A file with a mistake is ignored as a whole and the
rest of the mod still applies. Up to 64 characters for a name, 160 for a description; Turkish letters are drawn.

## Order and priority

Settings > Mods lists the installed mods; the **higher a mod is, the higher its priority**: when two mods change the
same thing, the upper one wins. Use the arrows to reorder, the check box to turn a mod on or off, Remove to delete it.
Changes apply the next time the game starts. A mod applies whole or not at all: if an enabled mod no longer fits (a
game file differs, a required mod is missing), it is left out, the list says why, and the other mods still apply.

## Level Remix Editor (`intro_10`, `intro_15`, `intro_20`)

Start **Rayman 3 HD Recompiled - Level Editor** (Start menu), **Classic / Advanced Editor...** on Settings > Mods, or
`Level Editor.cmd` in the portable folder. **Experimental 3D Level Viewer...** on Settings > Mods shows the same levels
with their original geometry and textures and offers limited editing of supported objects, paths and terrain. The Level Remix Editor changes three **existing** levels from your own
game data and saves the result as a mod. It does not create new levels or maps and is not a free-form level editor.
Choose the mode and level at the top right:

- **intro_20 terrain + FairyLight patch:** lower the green start-floor vertices within their verified range and add
  a FairyLight that follows graph A. Graph B and moved graph C waypoints are shown as DEVELOPMENT-ONLY: the released
  game refuses a mod that contains them.
- **Actor and waypoint remix (intro_10, intro_15, intro_20):** move existing actors (up to 25 units) and the
  waypoints of actor-owned routes (up to 6 units). The read-only collision is drawn behind them. Every item shows
  its evidence class:
  - **VERIFIED:** tested in the game at a new position.
  - **EXPERIMENTAL:** checked byte for byte, but its behaviour at a new position has not been measured; test it
    yourself.
  - **LOCKED / SCRIPT-OVERRIDDEN:** cannot be moved.

  Rotation, new actors, new waypoints and new links are not supported. Each project and each mod covers one level.
  The ground readout and **Snap to ground** are a geometric prediction from the static collision, not a behaviour
  guarantee. Warnings after Validate are advisory; the compiler decides. The **Presets** menu holds tested edits, for
  example two intro_10 red lums moved onto the flight path, the intro_20 FairyLight loop and three moved intro_20
  actors. Each is labelled with exactly the evidence of its tested items (VERIFIED, PLACEMENT VERIFIED or ROUTE
  SUPPORTED). The route panel lists each graph and can revert single nodes.

Edit, press **Validate**, then **File > Export mod folder** and **File > Import + enable exported mod**. The mod
appears in Settings > Mods like any other, marked `[changes game logic]`, and applies the next time the game starts.
While it is enabled the game awards no new achievements. Your game files and saves are never changed by the editor,
but progress saved while such a mod is on may depend on it: back up your saves first (each play session also keeps a
copy of the saves from before it in the installation's `save_history` folder). Projects (`*.r3hdmap.json`) and exports are saved where you
choose. **Help > What can this editor change?** repeats these limits. Close the editor before you uninstall, repair
or update the game: the installer refuses while it is open.

## Original PC (2003) texture mods

Two different things are easy to confuse:

- **Native larger-texture mods** (`hires`, above) are made for this port, from this game's own textures. They are the
  supported way to give the game sharper pictures, and `r3hd_texpack.py` makes them from any upscaled export.
- **Converting a texture mod made for the original PC release** (below) is a best-effort tool: the PC release has
  other texture names, sizes and contents, so some textures cannot be matched and every result has to be looked at.
  Large community high-definition packs for the PC release (for example HDDX) have not been tested with this port
  and no compatibility with them is claimed; one real PC texture mod has been converted and checked so far.

Texture mods for the original PC game made as Rayman Control Panel packages (`metadata.jsonc` plus `.gf` textures
under `...<archive>.cnt\<folder>\<name>.gf`) can often be converted:

    app\python\python.exe app\tools\r3hd_pcmod.py --game-dir data\content inspect pc_mod.zip
    app\python\python.exe app\tools\r3hd_pcmod.py --game-dir data\content convert pc_mod.zip converted_mod
    app\python\python.exe app\tools\r3hd_modkit.py --home . pack converted_mod converted_mod.zip

- Supported `.gf` pixel formats: 8888, 888, 565, 1555, 4444, 88 and paletted (one channel); 1 to 4 channels.
- Each `.gf` goes to the HD entry of the same name in every bundle that holds it and is resized to that entry's size
  (the HD textures are often larger). Without alpha in the source, the HD texture's own transparency is kept.
- A texture with no HD entry of that name is skipped and `inspect` says so. Models, sounds and anything that is not a
  `.gf` texture are not converted.
- `convert --hires` also keeps a source that is exactly 2, 4 or 8 times the HD entry's size on both sides whole, as
  the entry's `hires` picture (see "Larger textures"); other sizes are only resized to the HD size.
- One real PC texture mod has been converted and checked in the game so far; treat every conversion as something to
  look at in the game before you share it.
- The rights stay with the original mod's authors (and with Ubisoft for anything derived from the game's art):
  convert only what you may use, and do not share a converted mod unless its authors allow it.

## Sharing a mod

Share the `.zip` that `pack` wrote. Never put files exported from the game (`texture-export` pictures, game text,
sounds, anything from `data\`) into a mod you share, unless you made them yourself: a mod that changes a texture
should carry your own picture, a text mod only your own words.
