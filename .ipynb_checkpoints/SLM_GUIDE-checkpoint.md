# Using the slmsuite SLM demo

Start with the simulation. You do not need an SLM connected for the first run. The notebook's physical hardware mode is for a phase SLM that your computer recognizes as a second display. If the panel requires a vendor SDK instead, you need a different driver; do not select an unrelated monitor.

## 1. Run the simulation

1. Open `SLM_demo.ipynb` in Jupyter or VS Code and select a Python kernel. The kernel is the Python environment that runs the cells.
2. If the dependencies are missing, uncomment the `%pip install ...` line in the first code cell, run it with **Shift+Enter**, and restart the kernel. Comment the line again so it doesn't reinstall on the next run.
3. Leave `BACKEND = 'simulated'` and `DISPLAY = None`. Choose **Run All**. The connection cell should print `simulated: (480, 640) (rows, columns)`, and the preview should show vertical stripes. Nothing is sent to a physical display.
4. To experiment after **Run All**, rerun the connection cell (the last cell closed the simulation). Change `period_px` in the preview cell from `32` to `64` and press **Shift+Enter**. The stripes should be twice as far apart. Running the preview cell only calculates and plots the phase; the next cell, `slm.set_phase(phase, settle=True)`, writes it.

## 2. Connect a display-driven SLM

**Block the beam first. Run cells individually, not with Run All.** The connection cell opens a full-screen window on the selected display, and Run All would close it again immediately. A flat phase is not a shutter.

1. Connect and power the panel. In Windows **Settings → System → Display**, choose **Extend these displays**, keep your regular monitor as the main display, and set the SLM to its native resolution and 100% scaling. Disable color adjustments on the SLM display and follow the manufacturer's calibration instructions.
2. Run the cleanup cell if a previous connection is still open. In the configuration cell set `BACKEND = 'screen'`, leave `DISPLAY = None` for now, and replace the example `panel` values:

   | Setting | What to enter |
   | --- | --- |
   | `wav_um` | Laser wavelength in micrometers (e.g., 780 nm is `0.780`) |
   | `wav_design_um` | Wavelength for which the active phase lookup table is calibrated, in micrometers |
   | `pitch_um` | Pixel spacing `(x, y)` in micrometers, from the panel specifications |
   | `bitdepth` | Bit depth supported by the panel in its configured display mode |

   These parameters do not install a vendor lookup table. Configure the correct table separately if your panel requires one.
3. Run the configuration cell, then the discovery cell (`ScreenMirrored.info()`). Match the reported size and desktop position to the SLM in Windows. **Use the index reported by slmsuite**, not the Windows display number. If the panel cannot be identified unambiguously, stop here.
4. Enter that index as `DISPLAY` and **rerun the configuration cell**. Run the connection cell and check that the printed `(rows, columns)` matches the panel's `(height, width)`.
5. Run the preview cell. When the pattern looks right, run the apply cell (`slm.set_phase(...)`). The notebook plot shows the requested phase, **not a camera measurement**. Leave the cleanup cell unrun while you need the grating displayed. To change the pattern, rerun **preview → apply**; there is no need to reconnect.
6. When finished, block the beam, then run the cleanup cell. It writes flat phase and closes the SLM connection. Keep the beam blocked when disconnecting the panel.

## Common issues

- **`ModuleNotFoundError`:** Run the notebook's `%pip install` cell in the selected kernel, restart the kernel, and rerun the setup. The screen backend needs `pyglet`.
- **No selectable SLM:** Confirm the OS sees a separate, extended, non-primary display. Rerun discovery after changing display settings or reconnecting cables; the index may change.
- **Pattern disappears immediately:** Run All also executes cleanup. Reconnect and run through the apply cell only.
- **Preview changes but the panel does not:** Rerun the apply cell after editing `period_px`. Check that the connection output says `screen`, not `simulated`.
- **“Run the cleanup cell before reconnecting”:** Block the beam, run the last cell, then run the connection cell again.
