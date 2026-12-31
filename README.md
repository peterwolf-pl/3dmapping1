# 3D Mapping Studio

Local photo-calibrated projection mapping for macOS, Windows and Linux (Python + Qt + OpenCV). First release: one planar surface, e.g. a closed door, wall or flat panel. No cloud service.

## Install

Python 3.11 or 3.12 recommended.

    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt
    python app.py

Windows: activate with .venv\Scripts\activate. Set your projector as an extended display (not mirrored), choose its output resolution, disable dynamic keystone/zoom and keep it fixed.

## Workflow

1. Put the camera on a tripod facing the target, preferably approximately perpendicular. Photograph the unlit target (JPG/PNG). Keep camera zoom, crop, orientation and focus fixed. Convert HEIC to JPEG if necessary.
2. Open the app, select projector display and resolution. Load the reference image and select its corners in order TL, TR, BR, BL.
3. Display ArUco pattern full screen on the projector. The projection should fully cover the target. Photograph the resulting pattern from the same camera pose.
4. Import calibration image. If the camera moved, uncheck same-camera option and select the same physical four corners in the calibration image. The app detects marker IDs and automatically fits camera-to-projector homography using RANSAC and complete markers inside that polygon. At least three well-separated markers are required; increase grid density if necessary.
5. Calculate calibration and project the outline. Check every corner and center. RMS is a fit residual in projector pixels, not an independent measurement of physical alignment.
6. Export rectified reference PNG. Prepare animation in Blender, After Effects, DaVinci Resolve etc. using that image as canvas and retaining exact aspect ratio. Import MP4 (H.264 recommended) or still image and play. Every frame is warped to the calibrated polygon. Black pixels outside the region minimize spill; a projector cannot produce true black.
7. Save project JSON (references original files by path, not embedded). Reopen with assets still available. Always verify the outline after moving camera/projector, changing zoom, resolution or display scaling.

## Tests

    python -m unittest discover -s tests -v

Synthetic calibration, identity warp, invalid points, missing markers and output masking. Physical projector validation is still required.

## Limits

- Single planar target: real curved or stepped 3D geometry needs multiple separately calibrated surfaces or structured-light dense mapping, lens correction and a 3D model.
- User identifies the target corners. When the camera is fixed, one set is sufficient. Moving it requires manual corresponding corners.
- Video is silent, CPU-decoded and rendered; 4K and high frame rates depend on hardware. Blackout stops playback. The project saves geometry and source paths, not a rendered show.
- Use a front-facing camera for a physically proportionate template, or adjust the animation canvas externally. The rectified image aspect is estimated from image-space edge lengths, not physical measurements.
- Optical illusions depend on viewing position, surface reflectance and ambient light. The projector cannot reveal the real space behind closed doors.


## Multi-output mode (0.2)

The application now starts with one independent tab per external monitor/projector. Use **Dodaj wyjście** to add another available extended display; the primary display requires confirmation. Each output owns its own calibration, source image, media decoder, resolution, timer, preview and full-screen window. There is no application-defined fixed display count. Physical output count depends on your computer, adapters, OS and GPU.

- Use **Identyfikuj** to confirm the physical output. Calibrate each projector separately. Displaying a calibration pattern blacks out other channels to avoid marker interference.
- **Odtwórz wszystkie od początku** starts all calibrated channels with loaded media using one monotonic clock. **Pauza wszystkich**, **Blackout ALL** and **Zamknij wszystkie wyjścia** act on all connected channels. Esc closes only its own output. Other channels can also run independently.
- Save/load the JSON project separately in each tab. New projects record display identity and geometry and reject a mismatch; old projects are accepted on matching legacy display labels. Source files are still referenced by path.
- Screen disconnection closes and disables that output. Remove its tab and add the reconnected display; restore its saved project only if the display configuration matches, and verify the physical outline. Geometry changes invalidate calibration and require a new calibration photograph.
- Set the actual projector raster if OS-reported logical geometry times device pixel ratio differs from it. Disable mirroring and keep the controller on a different display.
- Shared-clock playback is best effort, not frame-locked/genlocked. Independent videos may have different durations and loop independently. Overlapping projection edge blending, multi-output project bundles and a shared panoramic canvas are not implemented. CPU decoding and warping limit concurrent resolution/frame rate.


## Calibration troubleshooting (0.2.1)

Select four corners on the unlit reference before calibration. The app guides you to the missing selection and shows point counts. If the camera moved, select corresponding corners on the calibration photo too. Use **Użyj całego kadru** only for a photo cropped precisely to the target. Detection combines native grayscale, local contrast enhancement and alternate threshold windows. Only complete markers inside one planar target are used; a minimum of three well-distributed markers is required. Do not mix markers from the door leaf, lintel and recessed side walls. Dim ambient lighting, avoid clipped highlights, use a tripod and retake the photo after any change to the grid or projector. The reported RMS is not a guarantee of absolute registration accuracy.

## Animation playlists (0.3)

Each projector has an independent playlist. Use **Dodaj pliki do playlisty** to select multiple videos/stills in one file dialog; later additions append. Use the up/down arrows to reorder, remove individual entries, double-click an item or use **Odtwórz zaznaczony** to start it, and **Od początku** to restart from the first entry. The current item is marked with a play symbol. With **Zapętl całą playlistę** enabled (default), the last item returns to the first; disable to stop after the final item. Stills use the configurable duration (default 5 seconds). Every entry uses the same calibration for that output. JSON retains paths, order, loop and still duration; old single-media projects migrate automatically. Global start restarts all ready playlists together; later transitions and loops are independent, not frame-locked. Transitions are direct cuts; codec startup can cause a small delay. Missing/unreadable media stops that output and reports the error. Video has no audio.

## Automatic session recovery and keep-awake (0.4)

Sessions are automatically saved every two seconds when settings change and at normal shutdown. On macOS the default location is `~/Library/Application Support/3DMappingStudio/session.json` (Windows AppData, Linux XDG config). It is outside the Git checkout and writes are atomic. Optional environment override: `MAPPING_SESSION_PATH`. Each display retains the solved homography, reference and calibration image paths, selected corners, output resolution, grid, camera mode, playlist order, selected clip, loop, still duration, selected tab and controller geometry. Media files are referenced rather than copied. Missing media remains in the list and is reported. Disconnected displays retain their last profile; only exact matching display configurations get automatic calibration recovery. A changed geometry requires new calibration. Startup restores the selected clip but does not open the projector or start playback automatically; verify the outline first. For initial migration from versions before 0.4, open your previously saved project JSON once. Settings not saved in an older version cannot be recovered retroactively.

Keep-awake is enabled by default while the app runs and can be disabled from the main panel. macOS uses `caffeinate -di -w PID` and refreshed, bounded user-active assertions; Windows uses SetThreadExecutionState. No persistent OS settings or administrator permissions are required. Manual locking, closing the laptop lid, battery exhaustion and managed policies are not overridden. Screen-saver behavior must be verified on the target macOS release; if needed set the system screen saver timeout to Never for the show. Linux idle inhibition is not implemented.

## Per-clip lighting and text (0.5)

Select a playlist entry and choose **Oświetlenie peryferii...**. Set a solid color or one of seven gradient modes, two colors, intensity, reach, smoothness, angle and protection margin. Presets and a geometry preview are available. Tick any playlist entries to receive the same setting; other entries are unchanged. Disable the effect for any selection using the same dialog. The background is cached in projector pixels and masked against the calibrated polygon and the interpolated media support. It is never applied during calibration, outline tests or blackout. Physical light coverage is limited to the projector raster, optics and visible surfaces.

Select an entry and choose **Warstwy tekstowe...** to add, edit, remove and reorder multiple text blocks. Select installed fonts, size (pixels relative to a 1080px-high source), color, opacity, bold/italic, alignment, percentage position and box dimensions, optional background and opacity. The preview uses the current or first frame of that entry. Text is rasterized before the perspective transform, so it follows the mapped film/image. Layers are static throughout each clip. The output is clipped to the source canvas. Fonts must be installed locally. Both lighting and text follow their individual playlist entries even when reordered and are automatically saved to the session and manual project JSON. Older projects have effects disabled by default.
