# Making mods for Rayman 3 HD Recompiled 2.0.0

A mod changes what the game reads, never the game files on disk: when the game starts, the enabled mods are checked
and laid over the game's data in memory. Turning a mod off (Settings > Mods) gives the original game back at the next
start. A mod is **data only**: a `mod.json` file plus pictures, sounds or movies. Nothing in a mod is ever run.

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
| `subtitle` | the text of one movie subtitle, and its times if you want | `vs.<language>.<movie>.<cue>` and a hash of the original cue |
| `subtitle-line` | one more subtitle in a movie | the movie's name and the language (see "Movie subtitles") |
| `subtitle-remove` | takes one of the game's movie subtitles away | like `subtitle` |
| `voice` | one spoken line in one language, from your own WAV recording | the game's name of the line, such as `VD_IN15_Murf_01_00` (see "Voices") |
| `sound` | one effect or one piece of music, from your own WAV recording | the game's name of the sound, such as `MV_Rm_01PowerGlove` (see "Effects and music") |
| `movie` | one of the game's twelve movies, from your own Bink 1 file | the movie's name, such as `intro` (see "Movies") |

Experimental gameplay-changing overrides: `script-constant`,
`macro-constant`, `designer-default`, `actor-position` and `waypoint-position`: one number inside an existing behaviour script, macro or
actor's starting values, or an existing actor's starting position, in a level; `actor-turn`: which way an existing actor
looks; and `object-copy`: one more object like one the
level already has (see "Script constants" below).

Not supported, and not to be expected from this port today: **models, animations, level geometry,
actors of a new kind, removed or tilted actors, new or longer scripts, any other script change, new files**, executable code of any kind, and
automatic conversion of arbitrary PC mods.

## The Mod Workshop: a mod without a command line

Settings > Mods > **Mod Workshop...** (also in the Start menu; `Mod Workshop.cmd` in the portable folder) is a window for
everything in this guide that needs no numbers from the game's scripts:

1. **New mod...**: a name, your name, and where the mod's folder should be made. **Start with** prepares a translation,
   voices, sounds or pictures: a working folder beside the mod with everything there is to fill in.
2. **Add**: choose something of the game from a list you can search, then your own file for it. The Workshop copies your
   file into the mod and writes the entry in `mod.json`. Adding another file for the same thing replaces the first.
   - **Voices** and **Sounds**: one recording for one sound of the game, or a folder of WAV files with the game's names.
   - **A song**: your song is cut into the pieces the game's music is made of.
   - **A film** (Bink 1) and **Film subtitles** (a `.srt` file; the game's own lines can be saved as a start).
   - **A picture**: save the game's picture, paint over it, bring it back in the same size or 2, 4 or 8 times as large.
     Several pictures chosen with Ctrl or Shift are saved to a folder; **Use a folder...** brings all of them back at once.
   - **A text**: choose a text of the game and write yours.
3. **Check** says whether the mod fits your game, and what to listen to or look at again.
4. **Use in the game** installs the mod and turns it on; it counts from the game's next start. After a change, press it again.
5. **Save as .zip...** makes the file you can share. It holds only your own files.

**Take out** removes entries from the mod. Files that are no longer used go to the folder `<your mod> - removed` beside it;
nothing of yours is deleted. A mod made by hand can be opened too, and its other entries stay as they are. The rest of this guide
explains the same things for `mod.json` and the command line.

**Show** puts the game's own beside yours. **Undo** takes the last step back. If a check finds a problem, the rows it is about are selected.
**Working folder...** is for larger work. It makes `<your mod> - working folder` with a table of all texts, the subtitles of every
film as `.srt` files, tables of the voices and sounds to record, and folders for recordings, pictures and films. Work there with
your own programs. **Bring in my files** then takes everything that is new or changed into the mod, as often as you like; a file
with a mistake is named and the others still come in. **Undo** and **Redo** go through your steps, also on another day.

When another mod of yours changes the same thing, the Workshop names it and says whose version the game uses.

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
  or does not fit the video-memory budget (1 GB by default; less on a card with under 4 GB, or when other programs need the card) is skipped with a line in the session log, and the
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

### Voices

Voices and movies need version 1.9.0 of the port: set `"min_port_version": "1.9.0"`. Older versions refuse the whole mod and
change nothing.

```json
{ "type": "voice", "line": "VD_IN15_Murf_01_00", "language": "en", "sound": "voices/murfy_01.wav" }
```

- `line` is the game's own name of the line. List the names, their lengths and their levels with
  `app\python\python.exe app\tools\r3hd_media.py voices data\content IN15` (the last word is a part of the name; leave it
  out for all 875 lines).
- `language` is `en`, `fr`, `es`, `it` or `de`: the game language in which your recording is heard. A dub into another
  language uses one of these, usually `en`, as translations do for text.
- `sound` is a **WAV: uncompressed, 16-bit, mono, 8000 to 48000 Hz, 0.05 to 60 seconds**. 22050 Hz is what the game
  uses. A line may be shorter or longer than the original. In the scenes tested the cutscene waited for it; a few
  scenes run on a timer, so listen to yours in the game.
- Mouth movement keeps the original line's timing.
- One level can hold 64 MiB of replaced voices, about 25 minutes at 22050 Hz. The heaviest level has 6 minutes.

**Many recordings at once.** Name each file like its line (`VD_IN15_Murf_01_00.wav`) and put them all in one folder:

    app\python\python.exe app\tools\r3hd_modkit.py --home . voices my-mod\voices --language en --write my-mod\voices.json

It names the files that cannot work, the recordings that are cut off, silent at the start or end, or much quieter than your others,
and the lines of each level that are still missing. `--write` saves the entries for your `mod.json`.

### Effects and music

*Needs a version newer than 1.9.0. Older ones refuse the whole mod and say so.*

```json
{ "type": "sound", "name": "MV_Rm_01PowerGlove", "sound": "music/power_glove.wav" }
```

- `name` is the game's own name of the sound. List the 3,115 names with their lengths and levels:
  `app\python\python.exe app\tools\r3hd_media.py sounds data\content RmStep` (the last word is a part of the name). Names that begin
  with `M` are music, `A` are the surroundings (wind, birds), `V` are cries and grunts, the others are effects.
- `sound` is a **WAV: uncompressed, 16-bit, mono or stereo, 8000 to 48000 Hz, up to 300 seconds**. A stereo recording for a mono
  sound becomes mono, a mono one for stereo sound is heard on both sides.
- A name counts in every level that has it. One level can hold 64 MiB of replaced voices and sounds together: about 12 minutes of
  stereo music at 22050 Hz, which is what the game uses, or 6 minutes at 44100 Hz.
- **Many effects at once.** Name each file like its sound and put them into one folder; the kit checks them and writes the entries:
  `app\python\python.exe app\tools\r3hd_modkit.py --home . sounds my-mod\effects --write my-mod\effects.json`. (Where a name has an
  apostrophe, write `_` in the file's name.)

**A whole song.** The game puts its music together from short pieces. The kit lists the tracks of a level, and cuts your song into
pieces of the right length:

    app\python\python.exe app\tools\r3hd_modkit.py --home . music intro_15
    app\python\python.exe app\tools\r3hd_modkit.py --home . music MI_For_01ExploA,MI_For_02ExploA song.wav --write my-mod\music

The second line writes the pieces to `my-mod\music` and their entries to `my-mod\music.json`. A short song starts again from its beginning.
The game may repeat a piece or change to another track when the action changes, and then your song jumps with it: several tracks
of a level belong together, so listen to it in the level.

### Movies

```json
{ "type": "movie", "name": "kna60", "video": "movies/kna60.bik" }
```

- `name` is one of `ubi`, `Logo_ESRB`, `trailer`, `intro`, `mount4x`, `fact22`, `kna60`, `menu10`, `menu20`, `menu30`,
  `outro`, `swamp51`. `r3hd_media.py movies data\content` lists their lengths and sound tracks.
- `video` must be a **Bink 1** file (it starts with the letters BIK and f, g, h or i; the maker of Bink offers
  tools that write it). MP4 and Bink 2 files cannot work: the game plays Bink 1 only.
- The picture must be 16:9, 320 to 1920 pixels wide, 10 to 60 frames per second.
- Sound: one track with ID 1, or five tracks with the IDs 1 to 5 for English, French, Spanish, Italian and German. Any other
  arrangement would be silent, so it is refused.
- Subtitles keep the original movie's times unless your mod sets them (next section). `check` gives a note when your movie is more
  than half a second shorter or longer and has no times of its own.
- A movie may have 256 MiB, all movies of a mod together 1 GiB.

`r3hd_media.py check-movie FILE data\content kna60` tests one file without a mod.

### Movie subtitles

*Needs a version newer than 1.9.0. Older ones refuse the whole mod and say so.*

Work with a SubRip file (`.srt`), which every subtitle program opens. First save the game's own subtitles of a movie as one:

    app\python\python.exe app\tools\r3hd_modkit.py --home . subtitles kna60 --language en --write kna60.srt

Change words, times, or the number of lines. Then turn your file into the entries for `mod.json`:

    app\python\python.exe app\tools\r3hd_modkit.py --home . subtitles kna60 kna60.srt --language en --write kna60.json

The tool names lines that go too fast to read, have more than two rows, are too wide, or begin after the movie's end. The game never
breaks a row by itself: what does not fit is cut off at both sides of the screen, so press Enter where a new row should start. Lines at the same time are
refused, because the game shows one at a time. Save the file as UTF-8. In the game, look with **Options > Audio > Subtitles** on: a new
profile starts with it off, so the intro of a new game shows none.

- `intro` and `mount4x` have no subtitles in the game; you can give them some. `ubi`, `Logo_ESRB` and `trailer` never show any.
- The game shows the subtitles of its own language: a mod for English needs `--language en`, and one for all five languages needs
  five files.
- By hand: `"start_ms"` and `"end_ms"` in a `subtitle` are milliseconds from the start of the movie. A new line looks like this:

```json
{ "type": "subtitle-line", "movie": "intro", "language": "en", "start_ms": 3000, "end_ms": 9500, "text": "First row\\lSecond row" }
```

### Letters the font does not have

The font already has the English letters and these: `¡ © ® ° ² ¼ ½ ¿ À Á Â Ã Ä Æ Ç È É Ê Ë Ì Í Î Ï Ñ Ò Ó Ô Õ Ö Ù Ú Û Ü Ý ß`
and their small letters except `ý`, and `ÿ`. Any other single character can be added with a `glyph`. Characters
other than `ğ Ğ ş Ş ı İ … Œ œ` need `"min_port_version": "1.8.0"`; older versions refuse the mod, they never show
wrong letters.

**Plan first.** Before you translate much, let a tool read a sample, or all of your text (`.txt`, `.csv`, `.json`, or a mod):

    app\python\python.exe app\tools\r3hd_modkit.py --home . letters my_texts.txt --write letters.json

It says which letters the font has, which ones can be made for you, which you have to draw, and which can never work. It tries
them in the font's picture and names the fewest letters to give up if there is no room. `--write` saves the overrides, ready for
your `mod.json`. The room of letters you have to draw is only estimated.

For Latin letters with one accent, stroke or tail, and for `ı … „ ” ; – —`, you can also name them yourself:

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
- **Turned objects** (development prototype, D-529): which way an actor looks. Override: the keys of an `actor-position` with
  `"type": "actor-turn"` and, in place of `position`, `"degrees"`: from -180 to 180 and not 0, to the left when seen from above,
  counted from the way the original looks. The actor turns about the vertical where it stands; its place and size stay, so an
  `actor-position` of the same actor may stand beside it. Everything an `actor-position` refuses is refused here too. An actor whose
  scripts turn it, such as one that looks at Rayman, does not keep the new direction. The level editor has it as Turned by.
- **Copied objects** (development prototype, D-528): one more object like one the level already has. Override: the same keys as
  an `actor-position`, with `"type": "object-copy"`; `model` and `instance` name the original, `position` is the place of the copy.
  `degrees` may be added: the copy then looks another way, as an `actor-turn` would do it.
  Up to 32 in one mod, all in one level; not together with a level patch in the same mod. The copy has a name, a state and a place
  of its own and shares the look and the scripts of its original. Refused: the first and last object of a level, objects without
  a second one of their kind, objects that another object carries, that are always active or whose scripts start sounds of their
  own, everything an `actor-position` refuses, and levels that leave too little memory. Scripts that name the original do not
  name the copy: a power-up that waits for a bonus generator was there at once when it was copied (E-823). Lums and gems were
  collected and counted. A saved game keeps totals and no list of single objects (seen with one added lum, E-485 and E-486): a
  loaded level has its copies again. Keep solid copies away from walls and from the place
  where Rayman starts: in one of seven test runs the level was no longer drawn after he had been pushing between copied barrels. The level file grows, so the mod needs a version
  of this game that knows `object-copy`, and it stays off at the start after a game that did not end normally. The level editor
  makes these with Edit > Copy selected objects.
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
same thing, the upper one wins. For movie subtitles, "the same thing" is one movie in one language. Use the arrows to reorder, the check box to turn a mod on or off, Remove to delete it.
Changes apply the next time the game starts. A mod applies whole or not at all: if an enabled mod no longer fits (a
game file differs, a required mod is missing), it is left out, the list says why, and the other mods still apply.

## Level Remix Editor

Start **Rayman 3 HD Recompiled - Level Editor** (Start menu), **Classic / Advanced Editor...** on Settings > Mods, or
`Level Editor.cmd` in the portable folder. **Experimental 3D Level Viewer...** on Settings > Mods shows the same levels
with their original geometry and textures and offers limited editing of supported objects, paths and terrain. The Level Remix Editor changes **existing** levels from your own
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

- **Actor remix (55 other levels):** every level was measured once in the running game. You can move an actor by up to
  5 units if it was seen to take a new place, and the points of a route by up to 2 units if an actor was seen walking
  the moved route. Everything else is locked and says why. This includes many objects whose own script can also move them: where
  the running game showed that one stays at its new place at the start of the level, that one object is free, and the others of
  its kind stay locked. An object that is still asleep at the start stays locked too, unless the others of its kind
  all took their new places. Level exits stay locked: a moved one may not open the next level. The list shows readable names
  where the game's script name is plain, and you can search for them ("crate", "door"). Nobody has checked what a moved actor does when the player
  comes near, so save under another name and try the level.

  Objects can be turned about the vertical where the running game kept the new direction, and copied where a copy was seen in the
  running game; every copy is experimental. Tilting, actors of a new kind, new waypoints and new links are not supported. Each project and each mod covers one level.
  The ground readout and **Snap to ground** are a geometric prediction from the static collision, not a behaviour
  guarantee. Warnings after Validate are advisory; the compiler decides. The **Presets** menu holds tested edits, for
  example two intro_10 red lums moved onto the flight path, the intro_20 FairyLight loop and three moved intro_20
  actors. Each is labelled with exactly the evidence of its tested items (VERIFIED, PLACEMENT VERIFIED or ROUTE
  SUPPORTED). The route panel lists each graph and can revert single nodes.

**Several things at once.** Shift+click adds a thing to the selection or takes it out, Shift+drag selects everything movable in a box. They
move together and keep their places relative to each other; where one of them reaches its limit, all stop. The dashed circle shows how far the
selected thing may go. The arrow keys and Page Up / Page Down move the selection by one step, Delete puts it back, Esc ends it. **Changed only** in the
finder lists what you have changed.

**Objects that belong together.** Many scripts name another object of the level: a switch names its door, a generator what it makes. When you
select an object, blue arrows lead from the script that names to the object it names, and the panel lists both directions. **Go to...** selects
one of them, **Select them too** adds those that can be moved, so that they keep their distances. After Validate a note says when you moved an
object that others name and left those where they were. Only the names stored in the level file are shown; what a script looks up while the game
runs is not.

Edit, press **Validate**, then **Use in the game**: it exports the mod, imports it and turns it on. Press it again after the next change. **File >
Export mod folder** and **File > Import + enable exported mod** do the same in two steps, for a folder you want to keep or share. Work that you have
not saved is kept every 15 seconds; after a crash the editor offers it again. The mod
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

## Looking at a mod before you share it

    app\python\python.exe app\tools\r3hd_modkit.py --home . inspect my_mod.zip another_mod.zip

`inspect` installs nothing. For each mod (a folder or a `.zip`) it says what the mod changes and the oldest version of the port
that understands it, the memory its larger pictures and voices need in the level that needs most, voice lines much longer than the
game's, movie subtitles too fast to read, files that no change uses, and required mods that are missing. For a translation it also
says how many of the game's texts are done, which ones lost a button picture or colour of the original, and which have a line wider
than the same text in each of the game's five languages: those may not fit on the screen, so look at them in the game. With several
mods, given in the order of your mod list, it also says which of them change the same things and which one wins. Add `--json` for a tool.

## Sharing a mod

Share the `.zip` that `pack` wrote. Never put files exported from the game (`texture-export` pictures, game text,
sounds, anything from `data\`) into a mod you share, unless you made them yourself: a mod that changes a texture
should carry your own picture, a text mod only your own words, a voice or movie mod only recordings you may give away.
The dialogue and movies of any edition of the game, dubbed ones included, belong to its publisher.
