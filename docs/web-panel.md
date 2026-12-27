# Clockpit web panel

The dashboard mirrors the 16 × 16 display, controls animations and brightness, charts device measurements, and manages Python updates and recovery. On first visit, browsers set to Polish get the Polish interface. Other browsers get English. Use **EN** or **PL** in the header to save a different choice. Both themes work on desktop and mobile.

## First installation over USB

1. Back up your working firmware and local `secrets.py`. Stop the application in MicroPico or Thonny.
2. Keep your Wi-Fi credentials in the ignored `secrets.py` and add your own panel password:

   ```python
   wifi_name = 'your_2_4_GHz_network'
   wifi_pass = 'your_wifi_password'
   web_password = 'REPLACE_WITH_YOUR_OWN_LONG_PASSWORD'
   # web_enabled = True  # optional; False disables the panel
   # web_port = 80       # optional
   ```

   Choose a unique password with 12-128 printable ASCII characters without spaces. Replace the example and keep credentials out of version control. Setting `web_allow_short_password = True` on the device lowers the minimum to 8 characters. Use a longer password whenever possible. Without `web_password`, Clockpit keeps its previous behaviour: Wi-Fi turns off after the NTP attempt.

3. Upload the **complete updated project** over USB, preserving this layout:

   ```text
   /main.py          protected launcher
   /clockpit.py      application moved from the former main.py
   /secrets.py       your Wi-Fi credentials and panel password
   /core/*.py        every source file, including __init__.py and panel modules
   /animations/*.py  all animations and __init__.py
   /web/index.html   self-contained interface
   ```

   MicroPico **Upload Project** now includes `.py` and `.html`. Keep desktop tools, tests, simulator, documentation and models off the board. Remove any old `.mpy` files with matching module names so they cannot shadow the new `.py` sources.

4. Reset Pico. Find the panel address in the USB console (for example, `Clockpit panel: http://192.0.2.123:80`) and open that address in your browser. Sign in with your panel password. A DHCP reservation on your router can keep the address stable.
5. Select the last module, **Network address**, using the panel or the case buttons. It scrolls the panel URL on the matrix, including a custom port. It refreshes the address every second and displays `NO WI-FI` or `PANEL OFF` when appropriate. The desktop simulator uses the illustrative address `http://192.0.2.123`.

Your computer or phone must be able to reach Pico's IP. Guest-network client isolation or blocked LAN access can prevent this. Identical SSID names are not required; connectivity between clients is what matters. Use a suitable main/IoT network if the guest network blocks access.

The panel uses local **HTTP without encryption**. Use a trusted LAN and do not forward its port to the Internet. The browser keeps the password in the current tab's `sessionStorage`; **Sign out** removes it. `secrets.py` is never listed or downloadable.

An optional HTTPS reverse proxy can authenticate the browser once. Generate a separate random token from at least 32 random bytes, encoded as unpadded URL-safe Base64. Store it privately as `web_proxy_token` on the device and in the proxy configuration. The proxy must authenticate every request, restrict origins for writes, discard incoming authentication headers and set `X-Clockpit-Proxy-Key` itself. Protect the connection to the device. Anyone with the token can upload code. The page checks for authenticated access over HTTPS and leaves session management to the browser when the check succeeds.

## Updating an existing panel

If you already have the 3D scenes and Pixel Studio, update `core/flight.py`, `animations/mod_spiral.py`, `core/live.py` and `clockpit.py` through **Files**. Keep any [custom GPIO assignments](wiring.md#firmware-connections) in the new `clockpit.py`. For older installations also include `core/display.py`, `animations/mod_clock.py`, `core/studio.py`, `animations/mod_pulsar.py` and `animations/mod_tunnel.py` from the same revision. The animations are built in. Restart once after all uploads.

On a device using a previous version of the page, update `web/index.html` over USB. An authenticated HTTPS proxy can serve the single HTML file itself and forward the existing API paths, including the query string on `/api/status`. This keeps the larger page transfer off the Pico. The local USB-installed page remains separate in that setup.

## Live matrix

The large canvas shows samples of successful LED writes. The browser decodes the native channel order and alternating row direction, including the temporary clock overlay. A fixed response curve keeps dim LEDs visible while preserving changes in brightness. Zero means no emitted light. The screen is a visual approximation of the LEDs.

Drag the brightness slider to preview a level on the current frame. Release to send a single change. Tap the percentage for an exact value, presets and a smaller preview. The numeric dialog sends only when you choose **Apply**. Both previews start from the original sample, so repeated adjustments do not degrade it. If the device is already at zero, no color information remains in the sample. The picture returns with the first nonzero hardware frame.

The 3D button toggles a rotatable model based on the v7 enclosure proportions. Phones start in 3D. Drag sideways to rotate the case, or vertically to scroll. Drag the model to rotate it and use **Reset view** to center it. In flat mode, swipe left or right to switch animations. Both views use the same LED data. The browser remembers the view separately for touch or narrow devices.

Use the eye icon to choose a preview mode. **Live** requests a short batch of frames about every 600 ms, with a slower interval for the clock and slow animations. **Eco** asks for just the latest frame every two seconds. **Off** keeps controls and telemetry available without image transfers. The camera saves the displayed frame as a PNG. The expand button opens the large view, and Escape closes it.

With the panel enabled, the firmware reserves five 768-byte buffers (3,840 bytes plus metadata). Only authenticated `GET /api/status?live=1` requests include pixels. Without an `after` sequence the reply carries the latest sample. Otherwise the server returns up to five recent samples in order. Each entry has a relative delay in milliseconds and a Base64-encoded buffer. The `order` array gives the byte offsets for red, green and blue. There is no frame history on flash. The dashboard requests `pack=4` for optional lossless compression. At brightness up to 15/255, samples that fit in four bits per channel are packed high nibble first and carry a third field equal to 4. Each packed frame is 384 bytes before Base64. Brighter frames and clients without this option keep the original format.

The one-client server serializes requests and streams files in 512-byte chunks. A long render can delay a response. Hidden tabs stop scheduling requests. Studio, Pico, Files and System poll status without pixels. Scrolling the matrix out of view stops batches. On phones the mini player shows one current frame per status poll, roughly every 2.2 seconds. Tap it to return to the large view. Off also stops image transfers in the mini player. Use Eco for a long session or switch the preview off to prioritize animation speed.

## Pico status

Choose **Pico** or tap the temperature beside the clock. Select a pin to see its physical number, GPIO and function. Selecting a button, the LED matrix or USB power jumps to the corresponding pin. With the map focused, use the arrow keys to move along or across the header.

![Pico pin map and device readings with example values](web-panel/pico.png)

| Reading | What it tells you |
| --- | --- |
| Chip temperature | An estimate from the internal ADC4 sensor. It measures the microcontroller die. Room temperature can differ considerably. |
| Wi-Fi signal | Received signal strength in dBm. Values closer to zero indicate a stronger signal. |
| Buttons | A pressed input reads LOW. Counts include press edges observed since startup. Holding a key counts once even if the action repeats. During pause you can see the current input levels, but the counters stop. |
| LED matrix | The configured output GPIO, brightness and number of successful software writes. The LEDs cannot confirm whether the physical panel lit up. |
| USB power | Presence of VBUS on the wireless board. This does not measure voltage, current or battery level. |
| Memory and system | Free MicroPython heap, the most recent and lowest free heap after periodic collection, board, firmware version and CPU clock. Collection figures appear after the first periodic collection, usually within 30 seconds. |

The **40-pin layout** is a reference for the component side with USB at the top. Button and matrix highlights come from the running firmware. Clockpit cannot trace wires. If a counter does not increase when you press the corresponding button, check that playback is active and compare your [wiring and GPIO configuration](wiring.md#firmware-connections). The matrix data line and unassigned analog inputs are never probed. Only configured inputs report levels.

The Pico tab refreshes about every 2.2 seconds. Select a temperature or signal tile for a graph with up to 32 samples kept in this tab. A dash means no reading is available. The [desktop preview](#preview-without-pico) and recovery mode supply no physical measurements. The documentation screenshots use labeled browser test data.

<img src="web-panel/pico-mobile.png" alt="Pico measurements and button counters on a phone" width="320">

## Interactive 3D animations

The two wide buttons at the top of the gallery select **3D Tunnel** and **3D Pulsar**. Their effects run on the clock, including when the page is closed. Select **With clock** to keep the hours at the upper left and minutes at the lower right. Spiral uses the same corner layout. Choose **Animation** for the unobstructed view.

| 3D Tunnel | 3D Pulsar |
| --- | --- |
| ![Tunnel and clock](animations/TunnelClock.gif) | ![Pulsar and clock](animations/PulsarClock.gif) |
| The 32-second flight passes through a neon grid, a helix, rotating gates and a star field. **Boost** adds four seconds of acceleration and warm highlights. | Three rings rotate around a luminous core. Every 16 seconds they align for a fly-through. **Open portal** starts that transition early. |

The strip beneath the real matrix preview shows the current section. An effect is available during regular playback with brightness above zero. The controls become available again when the effect finishes. Neither effect changes the brightness setting or writes to flash.

## Pixel Studio

![A pixel animation with four frames and a shared palette](web-panel/studio.png)

1. Select **Studio → Pixels**. Start with **New**, a template, **From clock** for the last visible sample or **Import image** for a local PNG, JPEG or WebP up to 8 MiB. The browser crops a central square and reduces it to 16 × 16 pixels with 15 colors plus black. The original file stays on your device.
2. Draw by dragging or using the arrow keys and Space. Use the eraser, fill tool or mirror button. A right click erases. Undo and redo work per stroke. Duplicate the selected frame up to a total of four and edit each copy. Changing a palette entry recolors all frames.
3. For a message, choose **Text**. Standard letters allow 48 characters and large letters allow 24. Polish letters, digits and a selection of symbols including ♥ are supported. Short messages stay centered. For a longer message the editor allows enough time for a complete pass.
4. Preview with the play button. **GIF** downloads one looping cycle. **Save design** keeps up to 12 editable designs in this browser profile. Clearing site data removes them. Opening a saved design only loads the editor.
5. Choose a duration from five seconds to five minutes and select **Show on clock**. The clock uses its existing brightness. Resume playback first if paused. The countdown and **End now** appear on the dashboard. The clock returns to the previous animation, mode and brightness on its own, even if the browser closes. Sending a different design replaces the current one. Regular controls and physical buttons end the show.

Studio uses a single authenticated control request. The device holds the show in RAM and writes no project files to flash. See [the packet format and memory limits](development.md#studio-playback).

<img src="web-panel/studio-mobile.png" alt="Touch controls in Pixel Studio" width="320">

## Controls and measurements

![Phone with the rotatable clock](web-panel/mobile.png) ![Gallery with the 3D mini player](web-panel/mobile-gallery.png)

- **Search** opens with the magnifier, Ctrl+K, Command+K or /. Find animations by Polish or English name, saved scenes and tabs. Use the arrow keys and Enter to select a result.
- **Precise brightness** opens when you tap the percentage. Select a low-light preset or enter a value from 0 to 255. Only Apply sends a change.
- Select an FPS, render time or memory tile for a graph and minimum, mean and maximum of up to 32 readings in this tab. The charts reuse existing status responses.
- **Controls:** select an animation, one of three modes, or brightness 0-255. Changes take effect immediately without writing settings to flash on every click. A restart restores the defaults from `clockpit.py`.
- **Pause animation:** stops new frames and leaves the last image visible. The panel remains available. After a file update, restart before resuming.
- **Favorites** filter the gallery. Use the star beside the active animation, then select Favorites to see the saved list.
- **My scenes** saves up to 12 named combinations of animation, display mode and brightness in this browser. Selecting one sends a single control request.
- **Start show** advances through the visible gallery every 15, 30 or 60 seconds. Shuffle and the slideshow skip the network address. Manual controls, loss of connection, leaving the dashboard or hiding the tab stop the show. The clock stays on the last selection.
- **Device time** follows the clock's Polish local time. If the device loses contact, the dashboard marks the connection offline and stops advancing the readout.
- **FPS:** actual application frame updates per second. Frame preparation includes rendering and LED output, consistent with serial diagnostics; preparation timing requires `DEBUG_STATS = True`.
- **Free memory:** current free MicroPython heap. Desktop preview values do not pretend to measure Pico performance.
- **System** reports the most recent preview rate separately from the hardware frame rate.

## Uploading Python

1. Open **Files**. Download the current file for an additional computer-side backup if needed.
2. Select a `.py` file and check **Destination path**: `clockpit.py`, `animations/mod_name.py`, or an allowed `core/name.py` file. The limit is **32 KiB per file**, with at most 16 different files pending a restart. Upload all related changes before restarting.
3. Confirm the upload. Animation pauses. The server receives into a staging file, verifies length and CRC32, then replaces the source. An interrupted receive or invalid checksum preserves the current file. CRC32 checks transmission integrity, not Python syntax or correctness.
4. For a **new animation**, register its module path, class name and display name using the second form. The class must accept `(xres, yres)` and implement `get()` according to the [animation API](development.md#animation-api). Updating an existing animation does not require registration. Custom registrations appear before Network address, so the address display remains last.
5. Click **Apply and restart**. The panel reconnects after startup; its password stays the same.

Uploading does not immediately execute the code. After restart, source runs with MicroPython's full device permissions, so upload trusted code. A `.bak` file preserves the version from before the current update series; repeated uploads before restart retain that baseline. The next series after a confirmed startup creates a new backup.

`main.py`, `core/__init__.py`, `core/portal.py`, `core/webfiles.py` and `core/webhttp.py` are protected from web updates. Changing those, Wi-Fi/password settings, `web/index.html`, or MicroPython itself requires USB. A faulty animation therefore cannot overwrite the code responsible for the recovery panel through the upload endpoint.

## Recovery

- An application import/loop error attempts to start the independent service panel. Its message appears under **System** and a traceback is saved in `clockpit-crash.log`.
- An update is confirmed after at least five successful frames and five seconds of application operation. If a reset happens earlier, the next boot enters service mode. This is a startup check, not a complete test of every animation.
- Hold the button on **GP5** (Mode by default) while powering on to force the service panel. This boot input stays on GP5 even if you remap Mode in `clockpit.py`. Alternatively, select **System → Enter service mode**.
- Under **Files & updates**, choose **Restore** beside the affected file, or upload a corrected version. Then restart Clockpit normally.

Service mode uses the same Wi-Fi and password; it does not create an open access point. Broken MicroPython firmware, credentials, protected files or filesystem corruption can still require USB. After a power interruption during replacement, startup attempts to recover a missing source from its `.bak`. This is individual-file recovery, not dual-bank flash updating. Keep power connected while writing.

## Preview without Pico

```bash
python tools/panel_preview.py
```

Open <http://127.0.0.1:8765>, demo password `clockpit-preview`. The server listens only on localhost. It uses the real page, HTTP server and built-in animations from this checkout. File operations affect disposable copies in a temporary directory. **Uploaded code is never executed, nothing is sent to Pico, and performance measurements are not simulated.** Custom registrations have no demo frames. Files disappear when the program stops. The standalone matrix simulator is also available through `python -m simulator.gui`.

## Validation

For browser checks, install Playwright and its Chromium browser, then run `python tools/check_panel.py`. Use `--browser PATH` for an existing Chromium or Edge executable. Add `--screenshots` to refresh the illustrations using the disposable localhost preview. These tests require no network credentials.

Run `python -m unittest discover -s tests -v`. Tests cover authentication, real HTTP connections, fragmented transfers, checksums, backups, interrupted writes, control validation, the scrolling address module, and service startup after an application error. The server uses [MicroPython nonblocking sockets](https://docs.micropython.org/en/latest/library/socket.html); the protected launcher follows the standard [MicroPython startup sequence](https://docs.micropython.org/en/latest/reference/reset_boot.html).

## Screenshots

These screenshots use the local browser preview with demo data.

![Controls](web-panel/controls.png)

![Files and updates](web-panel/files.png)

![Service](web-panel/service.png)

[Mobile view](web-panel/mobile.png)
