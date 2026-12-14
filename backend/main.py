"""PyInstaller 入口：python main.py 与打包后的 byq-backend.exe 都从这里启动。"""
import sys

from byq.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
