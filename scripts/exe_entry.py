"""PyInstaller 打包入口 / 源码模式启动入口：等价于 `python -m signpilot`。"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if os.path.isdir(os.path.join(_ROOT, "signpilot")) and _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from signpilot.interfaces.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
