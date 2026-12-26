# Clockpit web panel

The local English web panel selects animations, changes brightness and display mode, reports FPS/free heap/uptime, and uploads Python source with backup, restore, restart and service mode. It works on desktop and mobile browsers.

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

## Controls and measurements

- **Controls:** select an animation, one of three modes, or brightness 0-255. Changes take effect immediately without writing settings to flash on every click. A restart restores the defaults from `clockpit.py`.
- **Pause animation:** stops new frames and leaves the last image visible. The panel remains available. After a file update, restart before resuming.
- **FPS:** actual application frame updates per second. Frame preparation includes rendering and LED output, consistent with serial diagnostics; preparation timing requires `DEBUG_STATS = True`.
- **Free memory:** current free MicroPython heap. Desktop preview values do not pretend to measure Pico performance.

The server handles one connection at a time. The page polls status every two seconds and serializes its requests. Files stream in 512-byte chunks. The server runs cooperatively in the animation loop; a long frame calculation can delay a response. Wi-Fi and the panel use additional RAM and CPU. Their effect on physical Pico W FPS and available heap still needs measurement on the board.

## Uploading Python

1. Open **Files & updates**. Download the current file for an additional computer-side backup if needed.
2. Select a `.py` file and check **Destination path**: `clockpit.py`, `animations/mod_name.py`, or an allowed `core/name.py` file. The limit is **32 KiB per file**, with at most 16 different files pending a restart. Upload all related changes before restarting.
3. Confirm the upload. Animation pauses. The server receives into a staging file, verifies length and CRC32, then replaces the source. An interrupted receive or invalid checksum preserves the current file. CRC32 checks transmission integrity, not Python syntax or correctness.
4. For a **new animation**, register its module path, class name and display name using the second form. The class must accept `(xres, yres)` and implement `get()` according to the [animation API](development.md#animation-api). Updating an existing animation does not require registration. Custom registrations appear before Network address, so the address display remains last.
5. Click **Apply and restart**. The panel reconnects after startup; its password stays the same.

Uploading does not immediately execute the code. After restart, source runs with MicroPython's full device permissions, so upload trusted code. A `.bak` file preserves the version from before the current update series; repeated uploads before restart retain that baseline. The next series after a confirmed startup creates a new backup.

`main.py`, `core/__init__.py`, `core/portal.py`, `core/webfiles.py` and `core/webhttp.py` are protected from web updates. Changing those, Wi-Fi/password settings, `web/index.html`, or MicroPython itself requires USB. A faulty animation therefore cannot overwrite the code responsible for the recovery panel through the upload endpoint.

## Recovery

- An application import/loop error attempts to start the independent service panel. Its message appears under **Service** and a traceback is saved in `clockpit-crash.log`.
- An update is confirmed after at least five successful frames and five seconds of application operation. If a reset happens earlier, the next boot enters service mode. This is a startup check, not a complete test of every animation.
- Hold **Mode (GP5)** while powering on to force the service panel. Alternatively, select **Service -> Enter service mode**. The button remains active-low.
- Under **Files & updates**, choose **Restore** beside the affected file, or upload a corrected version. Then restart Clockpit normally.

Service mode uses the same Wi-Fi and password; it does not create an open access point. Broken MicroPython firmware, credentials, protected files or filesystem corruption can still require USB. After a power interruption during replacement, startup attempts to recover a missing source from its `.bak`. This is individual-file recovery, not dual-bank flash updating. Keep power connected while writing.

## Preview without Pico

```bash
python tools/panel_preview.py
```

Open <http://127.0.0.1:8765>, demo password `clockpit-preview`. The server listens only on localhost. It uses the real page and HTTP implementation, with disposable firmware copies in a temporary directory. **Uploaded code is never executed, nothing is sent to Pico, and performance measurements are not simulated.** Files disappear when the program stops. This preview is separate from the matrix simulator: `python -m simulator.gui`.

## Validation

Run `python -m unittest discover -s tests -v`. Tests cover authentication, real HTTP connections, fragmented transfers, checksums, backups, interrupted writes, control validation, the scrolling address module, and service startup after an application error. The server uses [MicroPython nonblocking sockets](https://docs.micropython.org/en/latest/library/socket.html); the protected launcher follows the standard [MicroPython startup sequence](https://docs.micropython.org/en/latest/reference/reset_boot.html).

## Screenshots

These are local browser previews, not measurements from a connected Pico.

![Controls](web-panel/controls.png)

![Files and updates](web-panel/files.png)

![Service](web-panel/service.png)

[Mobile view](web-panel/mobile.png)
