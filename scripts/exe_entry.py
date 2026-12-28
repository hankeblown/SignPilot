"""PyInstaller 打包入口：等价于 `python -m signpilot`。"""
import sys

from signpilot.interfaces.cli import main

if __name__ == "__main__":
    sys.exit(main())
