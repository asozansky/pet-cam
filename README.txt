PETCAM 1.1 - WINDOWS 10/11 (64-BIT)

START HERE
1. Extract this entire ZIP to a normal folder (for example C:\PetCam).
2. Plug in your USB webcam. Close other apps using the camera.
3. Double-click Start-PetCam.bat.
   First launch installs Python 3.12 if needed and the required packages.
   Internet is needed for this setup. Keep the launcher window open.
4. Use Add room / Edit room to name rooms and assign camera numbers.
   Click Start all cameras, then Open viewer. Select a room in the viewer.
5. For your phone, follow REMOTE-ACCESS.txt. Remote access needs Tailscale.

FEATURES
- Small native Windows control window; phone-friendly browser viewer.
- Up to 16 named rooms, each assigned a USB camera and quality preset.
- Multiple cameras capture simultaneously; the viewer shows one room at a time.
- Live video; camera number and three quality presets.
- Stop camera, pause only your viewer, fullscreen where supported, save photo.
- Random access code; reset access revokes all viewer sessions.
- Reconnect attempts after camera disconnection; no stale live picture on error.
- Windows automatic sleep prevention while capture runs.
- No subscription to PetCam, no ads, no automatic recordings, no audio.

ROOMS AND CAMERAS
Room names and assignments save to %LOCALAPPDATA%\PetCam\rooms.json.
Use Stop all, wait for capture to stop, then add, edit, or remove rooms.
At least one room is required. Names must be unique. Two rooms can share a
camera if they use the same quality; this opens that camera only once.
The viewer refreshes its room list automatically within about five seconds.
Each viewer can select a different room independently.

0 is usually the first camera. If it opens the laptop camera or no camera,
click Stop all, wait a few seconds, edit the room to camera 1, then Start all cameras.
Continue with 2 if needed. Quality changes require Stop all, Edit room, then Start all.
Camera indices can change after USB devices are moved; verify assignments then.
All cameras must be attached to this PC; this version does not connect to IP cameras.
Multiple webcams share USB bandwidth. Use Light quality if feeds stutter.
Camera numbers are Windows driver indices, not a list of detected models.
Enable Windows Settings > Privacy & security > Camera > desktop app access.
Older Windows versions may call the section Privacy > Camera.

LIMITATIONS / TROUBLESHOOTING
- This is a Python app with a launcher, not a precompiled or signed EXE.
- Setup downloads Python/OpenCV; installed footprint is larger than the ZIP.
- Video is repeated JPEG frames (5-10 capture fps), not smooth 30 fps video.
  Balanced viewing requests up to 8 frames/sec. Multiple viewers use more upload.
- Regular webcams require light; this does not add infrared night vision.
- Minimize the control window to leave it running. Closing it exits the app.
- No startup-on-boot, background Windows service, microphone, motion alerts,
  or continuous recording in this version.
- The browser's Save photo saves one JPEG using its normal download behavior.
- If the camera driver hangs, close and reopen PetCam and reconnect the USB cable.
- A Windows restart stops the app; reopen it and obtain the new access code.
- If setup fails, the launcher leaves the error visible. Do not run from inside ZIP.
- If the app is moved after setup, delete .venv and run the launcher again.
- Port 8765 must be free. Nothing is exposed directly on your Wi-Fi network.

VALIDATION
Automated server/auth/frame tests are included as test_petcam.py.
Run with .venv\Scripts\python.exe -m unittest -v test_petcam
The package was tested with synthetic frames in Linux. Windows camera hardware,
the Windows launcher, and an actual phone/Tailscale session need on-device testing.

UNINSTALL
Close PetCam and delete its folder. To remove room settings too, delete
%LOCALAPPDATA%\PetCam. Disable the Tailscale route as described in
REMOTE-ACCESS.txt. Python and Tailscale can be uninstalled separately if unused.

SOURCE
All application source is included: petcam.py and static/.
Dependencies retain their respective open-source licenses.
