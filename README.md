**English** · [Português](README.pt-BR.md)

# HTML2R36S — HTML5 game converter for the R36S (PortMaster)

A Linux app (`.AppImage`, **GTK4** interface) that converts an HTML5 game
into a **PortMaster** port for the **R36S** handheld (RK3326, ARM64,
640×480 screen, 1 GB RAM). The graphical interface needs glibc ≥ 2.39
(Ubuntu 24.04+, Debian 13, Arch/CachyOS, Fedora 40+); the command line
runs on older systems too. You can drag the game folder/zip onto the
window.

Converted games run on the **quixjs** runtime (JavaScriptCore + SDL2 +
OpenGL ES 2, no browser and no X11), embedded in every generated port —
the same runtime used by the official PortMaster ports of RPG Maker
MV/MZ, Construct, GDevelop, Phaser, PixiJS and three.js games.

## Using the converter

Download from the
[latest release](https://github.com/heitorlinux326-cloud/R36shtmlconverttool/releases/latest):

| Platform | File |
|---|---|
| Linux (any distro) | `HTML2R36S-1.3.0-x86_64.AppImage` |
| Linux (Debian/Ubuntu) | `html2r36s_1.3.0_amd64.deb` — new in 1.3.0 |
| Windows | `HTML2R36S-1.3.0-windows-x64.exe` or `HTML2R36S-1.3.0-windows-x64.msi` (installer, new in 1.3.0) |
| Android | `HTML2R36S-1.3.0.apk` — new in 1.3.0 |
| Any phone/browser | `HTML2R36S-mobile.html` (single offline file) |

Then, on Linux:

```bash
chmod +x HTML2R36S-1.3.0-x86_64.AppImage
./HTML2R36S-1.3.0-x86_64.AppImage
```

1. Pick the **game folder**, a **.zip** (e.g. an HTML5 export from
   itch.io) or a **single .html** file.
2. Check the compatibility report and adjust title, resolution, FPS
   (30 is more stable for heavy games), genre and controls.
3. Click **Convert for the R36S** and save the
   port `.zip`.

It also works from the command line:

```bash
./HTML2R36S-1.3.0-x86_64.AppImage ~/games/my-game --fps 30 -o mygame.zip
./HTML2R36S-1.3.0-x86_64.AppImage game.zip --analyze-only   # report only
./HTML2R36S-1.3.0-x86_64.AppImage --help
```

The interface is in English by default; use the language selector in
the window header or `--lang pt` for Brazilian Portuguese.

> On first launch the app installs itself into `~/.cache/html2r36s` and
> runs from there, so it does not depend on the AppImage FUSE mount
> (which drops mid-use on some distros). If double-clicking does
> nothing, run it from a terminal.

## Installing the port on the R36S

Copy the generated `.zip` (**without extracting it**) into PortMaster's
`autoinstall` folder on the SD card:

| Firmware | Folder |
|---|---|
| ArkOS / dArkOS | `roms/tools/PortMaster/autoinstall/` |
| ROCKNIX / AmberELEC | `roms/ports/PortMaster/autoinstall/` |

Open **PortMaster** on the device (it installs the port automatically),
restart, and launch the game from the **Ports** menu.

Manual alternative: extract the zip straight into the card's `ports/`
folder — the `Game Name.sh` file and the `gamename/` folder sit side by
side.

### Generated port layout

```
mygame.zip
├── My Game.sh               # shows up in the Ports menu
└── mygame/
    ├── port.json             # PortMaster metadata
    ├── gameinfo.xml          # EmulationStation metadata
    ├── port.toml             # game description for quixjs
    ├── quixjs.aarch64        # ARM64 runtime
    ├── libs.aarch64/         # SDL2_ttf, libvpx, libopus
    ├── fonts/  licenses/
    ├── screenshot.png  cover.png  README.md
    ├── r36s-controls.js      # buttons -> keys (automatic profile)
    └── gamedata/             # game files + save/
```

## Controls

With the **automatic** profile (recommended for keyboard games):

| Button | Key |
|---|---|
| D-pad / left stick | Arrow keys |
| A / B / X / Y | Space / X / Z / C |
| L1 / R1 | Q / E |
| L2 / R2 | Shift / Tab |
| Start / Select | Enter / Esc |

The mapping lives in `r36s-controls.js` inside the port folder and can
be edited. Games using the Gamepad API also receive the buttons
directly — for those, pick the **"Gamepad API direto"** (direct Gamepad
API) profile in the converter.

**Analog stick as mouse:** tick *"Analog stick as mouse"* (or pass
`--mouse` on the command line) and the left stick moves a virtual mouse
cursor in the game — **A** is the left click, **B** is the right click
and **L2/R2** are the mouse wheel. Great for games and menus that only
listen to the mouse. It combines with the automatic and Gamepad API
profiles (with automatic, A/B/L2/R2 and the stick stop sending keys;
D-pad, X, Y, L1, R1, Start and Select still do). The shim lives in
`r36s-mouse.js` inside the port folder.

> 1.2.1 fixes the analog mouse not responding on the R36S: events are
> now delivered to the canvas, body, document and window (quixjs does
> not bubble them), touch equivalents were added, and the cursor arrow
> is drawn onto the game canvas itself. Coordinates also match
> engines that convert from pageX/CSS size (e.g. GDevelop).
>
> 1.3.0 brings a redesigned interface on Linux (GTK4), Windows and
> mobile — grouped sections, a readable compatibility report with a
> friendly empty state, clear status/progress — plus new Android
> (.apk), Debian/Ubuntu (.deb) and Windows installer (.msi)
> packages. It also hardens extraction against zip bombs (2 GiB /
> 50,000-file limit with a friendly error), decodes CP437 file names
> in old Windows zips on mobile, reads zip64 archives on mobile, and
> fixes the Windows window freezing while analyzing large games and
> language switching mid-conversion.
>
> 1.2.2 is a bug-fix release from a full audit: keyboard events now
> reach canvas/body/document/window like mouse events do, shell
> injection via game title is escaped, zip-slip in the mobile
> version is blocked, corrupt zips/package.json no longer crash,
> invalid resolutions and fake cover images are rejected, and many
> smaller edge cases were fixed across Linux, Windows and mobile.

Runtime shortcuts: **Select+Start** quits, **Select+R2** returns to the
port menu, **Select+R1** takes a screenshot, **Select+L1** opens the
magnifier.

Saves (including `localStorage`) are stored in
`ports/<port>/gamedata/save/`.

## What works / what doesn't

quixjs is **not a full browser**. In general, these work well:

- Canvas 2D and WebGL1 (OpenGL ES 2)
- WebAudio with ogg/mp3/wav; `<video>` WebM/MP4
- Gamepad API, keyboard, `localStorage` persisted to disk
- RPG Maker MV/MZ, Construct 2/3, GDevelop 5, Phaser 2, PixiJS v4,
  three.js and plain JavaScript

These don't work, or only partially:

- `fetch()` (use XMLHttpRequest for local files), WebGL2, WebAssembly
  (so most Unity and Godot HTML5 exports won't run)
- Touch only (the R36S has no touchscreen; mouse-only games need the "Analog stick as mouse" option)
- HTML/CSS drawn on screen: only the `<canvas>` is shown — HTML menus
  need to be redrawn in canvas, or the game must draw everything there

The converter warns you in its report when it detects these cases.

## Building from source

You need, in a `research/` folder (not in this repo):

- `research/pbs/python/` — python-build-standalone 3.12 x86_64
- `research/appimagetool-x86_64.AppImage`
- `src/assets/runtime-aarch64/` — the quixjs 0.7.0 aarch64 release
  tarball contents (`quixjs` renamed to `quixjs.aarch64`, `libs` to
  `libs.aarch64`)
- GTK4 + PyGObject installed on the build system (Ubuntu 24.04):
  `sudo apt install python3-gi python3-cairo gir1.2-gtk-4.0
  adwaita-icon-theme librsvg2-common`

Then run `./build_appimage.sh`.

## Credits and licenses

- **quixjs 0.7.0** (GPL-3.0) by lowlevel-1989 —
  https://github.com/lowlevel-1989/quixjs
  (runtime source code; full licenses ship in each port's `licenses/`
  folder and inside the AppImage)
- Python (PSF) and GTK4 embedded in the AppImage.
- HTML2R36S itself is GPL-3.0; source in `src/html2r36s.py`.
