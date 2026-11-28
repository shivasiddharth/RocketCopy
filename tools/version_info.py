"""Writes a PyInstaller version-info file, so Windows shows proper names for
the .exe: "RocketCopy" in notifications, Task Manager and the file's
Properties > Details, instead of just the file name.

    python tools/version_info.py OUT_FILE "File description" ORIGINAL_NAME
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rocketcopy import APP_NAME, __version__  # noqa: E402

TEMPLATE = """VSVersionInfo(
  ffi=FixedFileInfo(filevers={nums}, prodvers={nums}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', '{app}'),
      StringStruct('FileDescription', '{desc}'),
      StringStruct('FileVersion', '{ver}'),
      StringStruct('InternalName', '{app}'),
      StringStruct('OriginalFilename', '{orig}'),
      StringStruct('ProductName', '{app}'),
      StringStruct('ProductVersion', '{ver}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def main() -> None:
    out, desc, orig = sys.argv[1:4]
    parts = [int(p) for p in __version__.split(".")][:4]
    nums = tuple(parts + [0] * (4 - len(parts)))
    with open(out, "w", encoding="utf-8") as f:
        f.write(TEMPLATE.format(nums=nums, app=APP_NAME, desc=desc, ver=__version__, orig=orig))


if __name__ == "__main__":
    main()
