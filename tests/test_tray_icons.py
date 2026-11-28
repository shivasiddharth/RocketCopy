"""The tray icon and the icon file. The tray test adds an icon to the
notification area for a moment and removes it; it shows no notification."""
import os
import struct
import tkinter as tk
import unittest

from rocketcopy import winutil
from rocketcopy.tray import TrayIcon, _clip


class IconFileTests(unittest.TestCase):
    def test_icon_has_every_size_windows_asks_for(self):
        with open(winutil.icon_path(), "rb") as f:
            data = f.read()
        count = struct.unpack("<HHH", data[:6])[2]
        sizes = sorted((data[6 + 16 * i] or 256) for i in range(count))
        for size in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256):
            self.assertIn(size, sizes)

    def test_images_exist(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for rel in ("rocketcopy/assets/app-256.png", "docs/banner.png", "docs/social-preview.png"):
            self.assertTrue(os.path.isfile(os.path.join(root, rel)), rel)


class TrayTests(unittest.TestCase):
    def test_clip(self):
        self.assertEqual(_clip("short", 128), "short")
        self.assertEqual(len(_clip("x" * 300, 128)), 127)

    def test_show_update_remove(self):
        root = tk.Tk()
        root.geometry("1x1+-100+-100")
        root.update()
        try:
            tray = TrayIcon(root)
            self.assertTrue(tray.show("Copying 2.1 GB of 4.6 GB (120 MB/s), 45%"))
            self.assertTrue(tray.visible)
            self.assertTrue(tray.set_tip("Copying 3.0 GB of 4.6 GB (118 MB/s), 65%"))
            tray.remove()
            self.assertFalse(tray.visible)
            self.assertFalse(tray.set_tip("gone"))
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
