# The assistant's animations

Flower, the paper plane in the corner of the app, and every animation in this folder (`*.mp4`, `avatar.png`) are
original artwork made for InfraFlow AI: drawn by `web/tools/plane_assets.py` (shapes and motion written in code, no
third-party pictures, fonts or animation) and part of InfraFlow AI under the same terms as the rest of the product —
it can be shipped to paying customers.

Rebuild after a change to the script: `python web/tools/plane_assets.py` (needs OpenCV, NumPy and ffmpeg); it writes
the MP4 files and `avatar.png` here and `web/src/pet/manifest.json`, then rebuild the web app.

The way the assistant behaves (idle cycle, drag-and-throw, sleep, snapping to the edge) follows the ideas of dsh-pet and
the DeepSeek Balance Whale Widget (MIT code); no picture, sound or animation from either project is used.
