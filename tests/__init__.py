"""Tests never touch real devices: HARDWARE_PROFILE=none disables the hardware layer."""
import os

os.environ.setdefault("HARDWARE_PROFILE", "none")
