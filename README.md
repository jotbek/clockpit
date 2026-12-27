# Clockpit

Digital clock, 16 animations and a network address display for a **16×16 RGB NeoPixel matrix**, running on **Raspberry Pi Pico W / Pico 2 W with MicroPython**. Includes a desktop simulator.

## Desktop simulator

Try the firmware animations on your computer without a Pico, network access or credentials. Install Python 3.8+ with Tk 8.6 or newer. On Windows, double-click **Clockpit Simulator.pyw** in the project folder. On any platform, run this command from the repository root.

```bash
python -m simulator.gui
```

![Desktop simulator showing Spiral, the LED preview, playback controls and the animation gallery](docs/screenshots/Simulator_Spiral.png)

Pick a tile or search by English or Polish name. Use **PL / EN** to switch languages. Drag **Brightness** or type a value from 0 to 255. **Speed** changes both motion and the virtual clock from 0.01× to 50×. Click the multiplier to return to 1×.

Try **3D Tunnel → With clock → Boost** or **3D Pulsar → Open portal**. Double-click the matrix to enlarge it. [See the enlarged tunnel with time](docs/screenshots/Simulator_Tunnel.png).

Hover over a pixel to inspect its coordinates, RGB and hex value. **RGB** shows the exact bytes sent to the simulated LEDs. **PNG** saves the current 16 × 16 frame at its actual brightness, even if playback continues while you choose a file.

| Shortcut | Action |
| --- | --- |
| Space / period | Pause or resume / advance one step while paused |
| ← / → | Previous / next animation |
| ↑ / ↓ / M | Simulate the case buttons + / − / Mode |
| [ / ] / 0 | Slower / faster / reset speed |
| Ctrl+F / Enter | Search / play the first match |
| B | Trigger Boost or Open portal when available |
| F / Esc | Toggle focus view / return to the gallery |
| R / Ctrl+S | Toggle raw RGB / save the frame as PNG |
| F1 | Show keyboard shortcuts |

The simulator runs locally. Its FPS counter measures the desktop preview. See [how the simulator works](docs/development.md#desktop-simulator) for timing, frame handling and tests.

## Hardware and wiring

| Connection | GPIO | Physical Pico pin | Other connection |
| --- | --- | --- | --- |
| Mode button | GP5 | 7 | Button to GND, e.g. pin 8 |
| Up / + button | GP13 | 17 | Button to GND, e.g. pin 18 |
| Down / − button | GP9 | 12 | Button to GND, e.g. pin 13 |
| NeoPixel data, serpentine wiring | GP22 | 29 | Matrix DIN |
| Pico supply | VSYS | 39 | +5 V after the main switch |
| Common ground | GND | 28 | Supply negative and matrix GND |

These are the default connections for Pico W and Pico 2 W. If your wiring differs, set `button_pins` in **+, −, Mode** order and `ledControlPin` in [clockpit.py](clockpit.py). Use GPIO numbers, which differ from physical pin numbers. The three inputs use internal pull-ups. Pressing a button connects it to ground. The [wiring guide](docs/wiring.md#firmware-connections) covers custom assignments and the separate GP5 recovery input.

Two English diagrams show the same firmware connections and a main switch that powers both the Pico and matrix. Each diagram includes physical pin numbers and a connection reference.

**Standard main switch** — [SVG](docs/wiring.svg) · [PNG](docs/wiring.png)

![Clockpit wiring with a standard main switch](docs/wiring.png)

**Illuminated four-terminal main switch** — [SVG](docs/wiring-illuminated.svg) · [PNG](docs/wiring-illuminated.png). The indicator connects between switched +5 V and GND, so it lights only when the clock is on. Terminal labels identify functions, not an assumed physical terminal order.

![Clockpit wiring with an illuminated four-terminal main switch](docs/wiring-illuminated.png)

The diagrams use direct GP22-to-DIN data wiring and no external protection diode. With this supply arrangement, **disconnect the +5 V wire from VSYS before connecting powered USB**; turning the main switch off alone does not isolate the matrix from USB power. Feed the matrix directly from the supply through the switch, and verify the switch's DC current rating for the actual LED load.

See [wiring details, switch specifications and USB procedure](docs/wiring.md).

## 3D-printed enclosure

![Clockpit v7 enclosure with its 16×16 LED grid and removable Pico holder](docs/enclosure/enclosure-v7.png)

The **[v7 Bambu Studio project with a 0.20 mm front](models/enclosure/bambu/LED16x16_Pico_v7_front_0p20mm_SUNLU.3mf)** has been confirmed by a successful physical print. It contains the reinforced enclosure, Pico holder, black SUNLU PETG settings for the **P2S / standard 0.4 mm nozzle**, and the saved slicing result.

Open the `.3mf` **as a complete project** to retain its settings. [Printing and assembly details](docs/enclosure.md) describe material assignment, validation and the separate [STL files](models/enclosure/stl/). The rear cover is excluded pending physical testing.

## Pico W / Pico 2 W setup

1. Install MicroPython for your board: [Pico W](https://micropython.org/download/RPI_PICO_W/) or [Pico 2 W](https://micropython.org/download/RPI_PICO2_W/).
2. Create an ignored `secrets.py` file:

   ```python
   wifi_name = 'your_ssid'
   wifi_pass = 'your_password'
   ```

3. Copy this layout to the Pico filesystem, preserving package `__init__.py` files:

   ```text
   /main.py        protected launcher
   /clockpit.py    application and controls
   /secrets.py
   /core/          all .py files
   /animations/    all .py files
   /web/index.html local web panel
   ```

4. Reset the board. `main.py` starts automatically.

**VS Code / MicroPico:** use **Upload Project** with this repository opened as the project folder. [Project settings](.vscode/settings.json) upload `.py` and `.html` files and exclude tests, simulator, tools, docs, enclosure models and caches. `secrets.py` is uploaded but stays ignored by Git. Existing unwanted files on the board need a one-time manual cleanup; upload filters do not remove them.

Defaults: **125 MHz**, brightness **96/255**, display **16x16**. Edit display/brightness settings in [clockpit.py](clockpit.py). Overclocking is disabled in [core/init.py](core/init.py): `OVERCLOCK_ENABLED = False`; the optional `overclock_freq` is 250 MHz.

Startup synchronizes the RTC through NTP, then disables Wi-Fi unless the optional web panel is enabled. If synchronization fails, the application uses the current RTC. The clock displays Polish local time, including daylight saving time. Keep `simulator/`, `tests/`, `docs/` and desktop tools off the board.

## Local web panel

![Clockpit web panel desktop preview](docs/web-panel/controls.png)

The optional Polish and English dashboard mirrors the **16 × 16 LED output**, including the clock overlay. Choose Live, Eco or Off, save a PNG, switch animations, or recall brightness and mode from a saved scene. Favorites, scenes, the slideshow and charts run in the browser. The panel also supports Python updates, backups and recovery. Enable it by adding a strong `web_password` to your ignored `secrets.py`. Without one, Wi-Fi turns off after NTP.

Drag the **3D enclosure** to rotate the live matrix. Phones keep a small 3D player in view while you browse. Preview brightness as you drag the slider, then release to apply. Tap the percentage to enter a precise value. **Ctrl+K** finds animations, saved scenes and tabs.

Open **[Pico](docs/web-panel.md#pico-status)** or tap the temperature beside the time. The interactive 40-pin map highlights the GPIOs your firmware actually uses. Check button presses, chip temperature, Wi-Fi signal, USB power presence and memory without stopping the animation.

![Pico status with example readings and the default wiring](docs/web-panel/pico.png)

In **[Pixel Studio](docs/web-panel.md#pixel-studio)**, turn the current frame or a photo into a four-frame animation, draw from scratch, or scroll a message with Polish letters. Save a GIF locally or send a timed show to the clock. The previous animation resumes even if the browser closes.

![Drawing a four-frame design in Pixel Studio](docs/web-panel/studio.png)

[Setup, updates and recovery](docs/web-panel.md). The first installation requires USB and the complete firmware layout above. For a desktop-only preview, run `python tools/panel_preview.py` and open <http://127.0.0.1:8765> (demo password: `clockpit-preview`). Uploaded demo files are temporary and never executed.

## Controls

Press **Mode** to cycle through the following modes.

| Mode | Up / Down | Display |
| --- | --- | --- |
| 0 | Next / previous animation | Animation |
| 1 | Brightness + / - 4, range 0..255 | Animation + temporary percentage |
| 2 | Next / previous animation | Animation + clock overlay |

Hold Up/Down to repeat. Animation selection stops at the first/last item.

## Animations

Listed in selection order; names link to source files. GIF previews loop automatically. Clock runs at 8x speed; Day Cycle shows 24 hours in 12 seconds. Other previews are illustrative, not Pico FPS measurements.

| Module | Effect | Preview |
| --- | --- | --- |
| [Clock](animations/mod_clock.py) | Time and fading seconds border | ![Clock](docs/animations/Clock.gif) |
| [Fire Plasma](animations/mod_fireplasma.py) | Heat-map fire | ![Fire Plasma](docs/animations/FirePlasma.gif) |
| [Game of Life](animations/mod_gameoflife.py) | Conway's cellular automaton | ![Game of Life](docs/animations/GameOfLife.gif) |
| [Donut](animations/mod_donut.py) | Rotating shaded 3D torus | ![Donut](docs/animations/Donut.gif) |
| [Spiral](animations/mod_spiral.py) | A rotating violet-to-rose ribbon that follows the gallery thumbnail. [With time](docs/animations/SpiralClock.gif) | ![Spiral](docs/animations/Spiral.gif) |
| [Matrix Rain](animations/mod_matrixrain.py) | Falling green trails | ![Matrix Rain](docs/animations/MatrixRain.gif) |
| [Ray Bouncer](animations/mod_raybouncer.py) | Bouncing lights and fading trails | ![Ray Bouncer](docs/animations/Bounce.gif) |
| [Color Vortex](animations/mod_vortex.py) | Rotating colour field | ![Color Vortex](docs/animations/ColorVortex.gif) |
| [Lava](animations/mod_lava.py) | Flowing sinusoidal colours | ![Lava](docs/animations/Lava.gif) |
| [Fireplace](animations/mod_fireplace.py) | Smooth flames, embers and drifting sparks | ![Fireplace](docs/animations/Fireplace.gif) |
| [Rainbow](animations/mod_rainbow.py) | Moving colour gradients | ![Rainbow](docs/animations/Rainbow.gif) |
| [Maze](animations/mod_maze.py) | Generated maze with a moving trail | ![Maze](docs/animations/Maze.gif) |
| [Santa Tree](animations/mod_santatree_16x16.py) | Tree with sparkling lights | ![Santa Tree](docs/animations/Santree.gif) |
| [Mandelbrot](animations/mod_mandelbrot.py) | Boundary-following fractal zoom | ![Mandelbrot](docs/animations/Mandelbrot.gif) |
| [Day Cycle](animations/mod_daycycle.py) | Local-time sky, travelling sun, twilight, moon and stars | ![Day Cycle](docs/animations/DayCycle.gif) |
| [Pulsar 3D](animations/mod_pulsar.py) | Three rotating orbits open into a portal. [With time](docs/animations/PulsarClock.gif) | ![Pulsar](docs/animations/Pulsar.gif) |
| [Tunnel 3D](animations/mod_tunnel.py) | A continuous flight through neon curves, helices, gates and starlight. [With time](docs/animations/TunnelClock.gif) | ![Tunnel](docs/animations/Tunnel.gif) |
| [Network Address](animations/mod_networkaddress.py) | Last module: scrolling panel URL, or Wi-Fi/panel status | ![Network Address](docs/animations/NetworkAddress.gif) |

Select **With clock** on Spiral, Pulsar or Tunnel for ice-blue hours in the top left and amber minutes in the bottom right. The dark margins protect the digits even when the tunnel lights flare. Use **Open portal** on Pulsar or **Boost** on Tunnel from the web panel or desktop simulator.

Day Cycle follows Polish local time. Its fixed sunrise/sunset hours default to **06:00 / 18:00**; edit `SUNRISE` / `SUNSET` in the module (seconds since midnight).

## Tests and diagnostics

```bash
python -m unittest discover -s tests -v
```

- Serial logs: firmware/reset cause, active module, CPU clock, heap, FPS and frame preparation time.
- `DEBUG_STATS = False` in `clockpit.py` disables periodic logs; memory maintenance still runs every 30 seconds.
- Runtime exceptions save a traceback and module/stage context to `/clockpit-crash.log`.
- Optional watchdog: set `WATCHDOG_TIMEOUT_MS = 8000` in `clockpit.py`. Default is `0` (disabled); once enabled, stopping at the REPL also triggers a reset.

[Development, animation API and profiling](docs/development.md) · [Stability audit and 8-hour Pico test](docs/stability-review.md)

License: [MIT](https://opensource.org/licenses/MIT).
