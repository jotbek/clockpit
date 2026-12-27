# Development

## Layout

| Path | Purpose |
| --- | --- |
| `main.py` | Protected launcher and recovery entry point |
| `clockpit.py` | Application loop, controls and configuration |
| `web/index.html` | Self-contained local panel, served without external assets |
| `core/live.py` | Bounded LED frame capture and authenticated preview data |
| `core/studio.py` | On-demand playback of temporary pixel animations and messages |
| `core/flight.py` | Monotonic animation timing and the high-contrast clock for Spiral, Pulsar and Tunnel |
| `tools/panel_preview.py`, `tools/check_panel.py` | Local panel simulator and optional Playwright browser checks |
| `docs/web-panel.md` | Panel setup, Python updates and recovery |
| `core/` | Hardware setup, display, colours, fonts, loading and diagnostics |
| `animations/` | Modules loaded on demand |
| `simulator/gui.py`, `simulator/widgets.py` | Desktop controls, LED preview, pixel inspection and PNG export |
| `simulator/runtime.py` | Desktop worker, hardware stubs and virtual clock |
| `tests/` | Firmware, native arithmetic and simulator regression tests |
| `tools/` | Desktop benchmark, Pico profiler, Donut soak test and animation preview renderer |
| `models/enclosure/` | Bambu Studio enclosure projects, standalone STL meshes and geometry validation |
| `docs/enclosure.md` | Enclosure versions, printing settings, material assignment and assembly |
| `docs/wiring.md` | Hardware connections, both power-switch variants and USB supply procedure |

## Animation API

Create `animations/mod_example.py` with a class accepting `(xres, yres)`. Its `get()` returns:

```python
(is_full_frame, delay_seconds, changes)
```

- Full frame: reusable RGB `bytearray`, length `xres * yres * 3`; pixel offset `(x * yres + y) * 3`. Legacy `frame[x][y]` matrices also work.
- Incremental frame: sequence of `(x, y, (r, g, b))`; omitted pixels retain their colour.
- Delays are in **seconds**, including the legacy `delay_ms` variable in `clockpit.py`.

Register `('animations.mod_example', 'Example', xres, yres)` in `clockpit.py`, or use the web panel registration form after uploading the module. The loader currently forwards only the resolution, so configure other parameters through constructor defaults or extend `create_module()`. On switches it releases the module cache entry and parent package attribute. Reuse buffers and keep retained state bounded.

| Module | Default delay | Other timing controls |
| --- | --- | --- |
| Donut | 0 s | `speed=0.04` radians/frame; second axis runs at 65% |
| Fireplace | 0.02 s | Fuel changes gradually; at most four fading sparks |
| Color Vortex | 0.1 s | `speed=0.2` radians/frame |
| Spiral | 0.024 s | One rotation every 3.142 seconds, independent of the frame rate |
| Game of Life | 0.1 s | Separate 0.5 s reset pause |
| Day Cycle | 0.25 s | Rebuilds the sky once per local RTC second; sunrise 06:00, sunset 18:00 |
| Pulsar | 0.012 s | 16-second orbit cycle, with an optional early portal opening |
| Tunnel | 0.012 s | 32-second flight, with an optional four-second boost |

Frame preparation and LED output add to these delays. Spiral, Maze and Game of Life use monotonic, wrap-safe timing.

Clock and Day Cycle share Polish DST rules in `core/localtime.py`. Day Cycle uses fixed, configurable local daylight hours rather than astronomical times; the moon is a decorative crescent. Its RGB frame and ridge use 784 buffer bytes at 16x16, excluding object overhead. The simulator's virtual clock controls the sky too.

## Studio playback

Support is indicated by the presence of the `studio` field in authenticated status. Its value is null when idle. During a show it reports the kind, total seconds and seconds left. The status field omits the design payload. The opt-in live preview still shows the physical output.

Send `{"studio":{"kind":"pixels","step":320,"seconds":30,"data":"…"}}` to `POST /api/control` or send `{"studio":null}` to stop. Use an integer duration of 5, 10, 30, 60 or 300 seconds. The payload is canonical Base64 and the complete JSON request must fit the server's 1,024-byte limit. A Studio command cannot be mixed with other controls.

| Kind | Decoded data | Step in milliseconds |
| --- | --- | --- |
| `pixels` | 16 RGB triples, then one to four 128-byte frames. Each byte holds two row-major palette indices, high nibble first. | 180–1,000 |
| `text` | One RGB triple followed by 1–320 little-endian 16-bit column masks. Bit 0 is the top LED. | 50–1,000 |

The browser handles glyphs, photo conversion, previews and GIF export. The Pico stores at most 643 decoded bytes, up to 48 scaled color bytes and a 768-byte copy of the pre-show display. These sizes exclude code, object overhead and transient request buffers. The MicroPython runtime imports the player on demand and drops the module reference when playback ends. A static design needs a single LED write. Moving designs advance from wrap-safe monotonic time and skip missed steps. A scrolling cycle takes `(columns + 16) × step` milliseconds. The player rejects durations too short for one pass.

The saved output includes any clock overlay. Restoring it also rebuilds the unoverlaid working buffer from the existing display base, so sparse animations resume correctly. The application still handles Wi-Fi, physical controls and the optional watchdog during playback.

## Native rendering

[Viper](https://docs.micropython.org/en/latest/reference/speed_python.html#the-viper-code-emitter) compiles selected integer loops to machine code on Pico. `core/native.py` supplies desktop buffer views; the simulator runs the same algorithms without native acceleration.

| Module | Native work |
| --- | --- |
| Matrix display | Serpentine addressing, exact 8-bit scaling, overlay backup and restoration |
| Clock | Seconds trail fading and projection onto the border |
| Live preview | Optional lossless packing of two dim channels per byte |
| Donut | Q12 geometry, lighting, depth buffer and projection through a reciprocal table |
| Fire Plasma | Q12 heat propagation and palette mapping |
| Fireplace | Double-buffered heat flow, spatial/temporal smoothing and subpixel spark rendering |
| Rainbow / Color Vortex | RGB interpolation or angle lookup using a precomputed hue palette |
| Spiral | Precomputed polar coordinates, rotating phase and integer HSL conversion |
| Mandelbrot | Q26 escape iterations and palette lookup; 13-bit multiplication limbs keep intermediates within 32 bits |
| Pulsar | Q10 sine table, perspective projection, depth and subpixel coverage |
| Tunnel | Ray intersections with 33 nested tube sections, polar coordinates, four moving wall patterns |

Spiral, Pulsar and Tunnel reuse a packed, column-major buffer. In mode 2 the application writes the corner digits into that buffer before the brightness pass. Each scene regenerates the entire image on the next frame. Ten bytes of glyph masks update when the local minute changes. Timing uses wrap-safe millisecond differences for motion and the UTC RTC for time. At 16 × 16 the retained buffers occupy 1,290 bytes for Spiral, 1,162 bytes for Pulsar and 1,039 bytes for Tunnel, including the frame and masks. These figures exclude code, object overhead and shared display buffers.

Spiral uses the same Archimedean curve as the gallery tile. For each pixel at radius `r` and angle `a` around (7.5, 7.5), the phase in radians is `(1.45*r - a + 8 + 2*t) mod 2π`, where `t` is elapsed time in seconds. The ribbon covers phases below 2.8 inside radius 7.7. The constructor stores one byte each for initial phase and hue offset per LED. The Viper loop rotates the phase and shades the ribbon without per-frame trigonometry.

An authenticated `POST /api/control` with `{"effect":"portal"}` or `{"effect":"boost"}` triggers the matching active animation. Status includes `effect` with the available action or its current phase, plus `section` for Tunnel. Invalid, repeated or mixed commands are rejected. The normal gallery remains usable during either effect.

Donut uses 48 ring × 24 tube samples, a 192-entry reciprocal table and reused buffers totalling 2066 bytes at 16x16. Mandelbrot's buffers total 2238 bytes. These figures exclude object overhead, compiled code and application display buffers. Donut follows the [original torus derivation](https://www.a1k0n.net/2011/07/20/donut-math.html) and [fixed-point optimisation](https://www.a1k0n.net/2021/01/13/optimizing-donut.html).

## Desktop simulator

Run `python -m simulator.gui` in the repository root. See the [control guide and keyboard shortcuts](../README.md#desktop-simulator). The desktop simulator uses only Python and Tk. It runs `clockpit.py` with local replacements for the Pico hardware and clock. The web panel preview in `tools/panel_preview.py` is a separate tool.

The worker owns the active animation. It applies queued controls between updates and keeps only the most recent LED write for the GUI. Slider drags are combined before entering the queue. Direct settings omit firmware feedback banners, while the case buttons exercise the firmware button actions. Pausing freezes the virtual clock and parks the worker. A control can still request a fresh frame. A single step advances virtual time by the larger of the current animation delay and 1/30 second.

The GUI targets 30 refreshes per second. The displayed FPS counts new snapshots, so it can be lower for slow animations and drops to zero during an idle pause. The renderer reverses the serpentine wiring and reorders GRB to RGB. It reuses LED shapes and sends one binary PPM image to Tk per changed preview. The shaded view uses the same fixed brightness curve as the browser. The inspector, raw view and PNG export all use the original LED bytes. Gallery thumbnails come from the local GIFs in `docs/animations/`. Missing thumbnails fall back to text.

Only one runtime can own the process-wide firmware stubs. Tk updates and garbage collection stay on the GUI thread. Heap figures are synthetic and diagnostic timing uses real time at every playback speed.

Run the simulator tests with the following command. The GUI tests exercise hidden Tk windows and skip when no display is available.

```bash
python -m unittest discover -s tests -p "test_simulator*.py"
```

## Diagnostics and profiling

The authenticated `GET /api/status` response can include `temperature_c`. On RP2, the firmware averages 16 internal ADC readings and caches the result for two seconds. It uses the [Raspberry Pi temperature example](https://github.com/raspberrypi/pico-micropython-examples/blob/master/adc/temperature.py) with a nominal 3.3 V reference. This gives an approximate die temperature.

The [Pico tab](web-panel.md#pico-status) requests `GET /api/status?hardware=1` instead of LED batches. Its optional `hardware` object reports the board, MicroPython version, heap statistics, GPIO assignments, button inputs and press counts, total matrix writes, RSSI and VBUS presence. The order in `button_pins` and `presses` is +, −, Mode. The same order applies to the low three bits of `buttons`, with 1 meaning pressed. Counts track rising edges of that logical mask and wrap at 2²⁹. Auto-repeat does not add presses. The pin map never configures GPIOs.

The firmware reads [RSSI](https://docs.micropython.org/en/latest/library/network.WLAN.html#network.WLAN.status) from the current station connection and VBUS from WL_GPIO2 at most once every two seconds on demand. The [Pico W datasheet](https://datasheets.raspberrypi.com/picow/pico-w-datasheet.pdf) describes the shared Wi-Fi clock and VSYS path. Clockpit leaves that ADC3 input alone. Missing measurements are omitted or null. No sensor history is written to flash.

Regenerate the README previews with `python tools/render_previews.py` (desktop only; requires Pillow). Pass class names to update selected GIFs, for example `python tools/render_previews.py Fireplace DayCycle`. The exporter uses animation code and the shared display renderer with a deterministic virtual clock. Zero-delay modules use a nominal 25 updates/s; output is 160x160 at about 12 FPS.

`DEBUG_STATS` and `STATS_INTERVAL_US` in `clockpit.py` control periodic logs (default: every 5 seconds).

- **FPS (updates):** generated animation frames per second, including updates without LED writes.
- **render avg/max:** preparation time including generation, rendering, overlay and LED output.
- **render share:** preparation time divided by elapsed time; excludes controls, feedback banners and deliberate delays. It is not total CPU utilization.
- **free after GC/min:** latest/minimum free Python heap after 30-second memory maintenance. Collection runs independently of periodic logging.

Desktop benchmark (not a Pico performance measurement):

```bash
python tools/benchmark_desktop.py
```

For Pico timing and RAM, stop `main.py`, copy `tools/profile_pico.py` to `/profile_pico.py`, then run in the REPL:

```python
import profile_pico
profile_pico.run(1000)
```

The profiler measures frame generation and rendering, excluding deliberate delays and LED transfer; it does not light the LEDs. It reports free heap before loading, with animation state allocated, and the minimum observed during the run.

See the [stability review](stability-review.md#validation-and-device-follow-up) for crash-report interpretation, watchdog behaviour and the physical 8-hour Donut test. Desktop tests do not certify Pico FPS or long-running hardware stability.
