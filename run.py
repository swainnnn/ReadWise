# -*- coding: utf-8 -*-
"""ReadWise 启动入口：python run.py [--port 8137] [--host 127.0.0.1]"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.server import serve  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="ReadWise 英文阅读词汇训练系统")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("READWISE_PORT", "8137")))
    args = parser.parse_args()
    serve(args.host, args.port)


if __name__ == "__main__":
    main()
