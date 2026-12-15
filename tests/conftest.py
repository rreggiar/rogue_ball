import os

# Render tests draw to off-screen surfaces; never open a real window.
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
