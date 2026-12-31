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
