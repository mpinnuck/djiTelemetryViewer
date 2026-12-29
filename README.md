# DJI Air 3S: MP4 Telemetry Viewer

A desktop app that shows the flight telemetry stored inside original DJI Air 3S `.MP4` files. It is the companion to [srt_viewer](https://github.com/mpinnuck/srt_viewer), with the same look and exports, but needs only the video file.

The drone records this data on board beside the video, so it carries on when the remote controller's signal is lost. For those missions it is the most complete flight record available.

**The data only covers the time the camera was recording.** To capture a whole flight, start recording before take-off and stop after landing.

## What the MP4 has that the SRT doesn't

| Data | SRT | MP4 |
|---|---|---|
| Position, altitude, camera exposure | Yes | Yes |
| Ground speed and vertical speed | Worked out from positions | Measured by the drone |
| Drone heading, pitch and roll | No | Yes |
| Gimbal pitch and direction | No | Yes |

There is no battery level, stick input, warning or signal-lost marker in the fields decoded so far.

## Install and run

Needs macOS and Python 3.9+ with Tk. HUD video export also needs ffmpeg (`brew install ffmpeg`).

```bash
cd ~/Dev/GitHub/djiTelemetryViewer
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python dji_telemetry_viewer.py
```

You can pass a clip on the command line: `python dji_telemetry_viewer.py clip.MP4`

If Python reports that `tkinter` is missing, run `brew install python-tk`.

On macOS, settings are stored in `~/Library/Application Support/DJI Telemetry Viewer/config.json`.

## Build the app

```bash
.venv/bin/pyinstaller --clean --noconfirm "DJI Telemetry Viewer.spec"
rm -rf "/Applications/DJI Telemetry Viewer.app"
ditto "dist/DJI Telemetry Viewer.app" "/Applications/DJI Telemetry Viewer.app"
```

Quit the app before replacing it. Remove the existing bundle first: copying a new
app over an old one merges their contents and can leave stale runtime files behind.
The app appears in Finder's **Open With** menu for MP4 files without becoming their default.

## Using it

Open a clip with **Open MP4**, or drop one on the window. Only original camera files work, because editing or re-encoding removes the telemetry. A **Loading…** message is shown in the middle of the window while a clip is read.
Use the **Files** panel to choose a folder and select an MP4 to open it. Click the displayed folder path to choose another folder; the last browsed folder is remembered. If it is unavailable at startup (for example, an ejected card), the nearest existing folder is shown instead. Double-click a folder to navigate into it. Use **Refresh** to pick up changes to the folder.
Use **Sort: A-Z** / **Sort: Z-A** to toggle clip filename order; folders stay at the top.
The **Size** column shows each MP4's file size in decimal GB to one decimal place.
Select multiple clips with Shift-click or Command-click (Control-click on Windows/Linux), then right-click and choose **Delete** to move the selected clips and matching SRT files to the Trash after confirmation. Multiple selections do not open a new clip. Folders are not deleted. Deleting the open clip stops playback.
After deletion, the file at the first deleted position is selected and opened, or the previous file if that position is past the end. If no clips are left, the old telemetry stays on screen.

- **Flight path:** track coloured by relative altitude over Esri satellite imagery.
- **Altitude:** relative or absolute, with height above ground (HAG) once the terrain data arrives.
- **Ground speed:** km/h or m/s.
- **Third chart:** choose heading (drone, camera and direction of travel), gimbal pitch, drone pitch and roll, or vertical speed.

**Inspecting a moment:** click or drag on any chart, or click the track. The map marker shows where the nose (solid) and camera (dashed) point, and the values appear under the map. The left and right arrow keys move one second; with Shift, 0.1 second.

### Exports

| Button | Output |
|---|---|
| Export CSV | Every field, 10 samples a second |
| Export KML | Track with start and end markers |
| Google Maps / Google Earth | Opens the track in the browser or Google Earth |
| Export HUD Video | Copy of the clip with telemetry burned in. The preview shows the selected moment |

## Accuracy notes

- **Height above ground** = relative altitude + terrain height at take-off − terrain height below the drone. If a clip neither starts nor ends within 5 m of take-off height, the take-off point is unknown, so the start of the clip is used and HAG is marked approximate. Terrain comes from Open-Meteo (about 90 m grid).
- **Absolute altitude** is the drone's barometric value and can be well off true height above sea level.
- **Time** comes from the matching SRT if it is in the same folder, otherwise from the file name (to the second).
- **Shutter** is the exact value, so 1/667 here is 1/640 in the SRT.
- DJI doesn't publish the format. Field meanings were worked out on an Air 3S by comparing with its SRT files; other models may differ.

## Code structure

MVVM, one responsibility per file. The entry point stays in the project root; everything else lives in a package folder.

| File | Purpose |
|---|---|
| `dji_telemetry_viewer.py` | Entry point |
| **`model/`** | |
| `mp4_track_reader.py` | Finds a data track's samples in the MP4 index |
| `protobuf_message.py` | Protobuf wire-format reader |
| `telemetry_parser.py` | Turns the `djmd` track into telemetry frames (field map at the top) |
| `telemetry_frame.py` | One telemetry sample |
| `flight_stats.py` | Summary figures |
| **`service/`** | |
| `terrain_service.py` | Terrain elevation and height above ground |
| `tile_service.py` | Satellite imagery |
| `config.py` | Settings in the user's application data folder |
| **`export/`** | |
| `csv_exporter.py`, `kml_exporter.py`, `google_maps_page.py` | Exports |
| `hud_exporter.py` | HUD subtitles and ffmpeg (adapted from srt_viewer) |
| **`viewmodel/`** | |
| `telemetry_view_model.py` | State and operations for the main window |
| `hud_view_model.py` | HUD export |
| **`view/`** | |
| `main_window.py`, `file_explorer.py`, `map_panel.py`, `video_panel.py`, `timeline_chart.py`, `hud_dialog.py` | Windows and panels |
| `blit_canvas.py` | Chart canvas with a fast cursor |
| `ui_dispatcher.py` | Passes background results to the Tk thread |
| `theme.py`, `desktop.py` | Styling; opening files in other apps |

Tests use generated clips, so no footage is needed:

```bash
python -m unittest discover -s tests
```
