#!/usr/bin/env python
# -*- coding: utf-8 -*-
#  Copyright (c) Huawei Technologies Co., Ltd. 2025-2026. All rights reserved.

"""综区规划可视化本地服务命令行入口。"""

import argparse
from typing import Optional, Sequence

from backend.config import DEFAULT_HOST, DEFAULT_PORT
from backend.server import create_server


def build_argument_parser() -> argparse.ArgumentParser:
    """创建命令行参数解析器。"""

    parser = argparse.ArgumentParser(description="启动综区规划可视化本地服务")
    parser.add_argument("--host", default=DEFAULT_HOST, help="监听地址，默认仅允许本机访问")
    parser.add_argument("--port", default=DEFAULT_PORT, type=int, help="监听端口")
    return parser


def main(arguments: Optional[Sequence[str]] = None) -> None:
    """启动服务并持续处理请求。"""

    options = build_argument_parser().parse_args(arguments)
    server, _ = create_server(options.host, options.port)
    print(f"综区规划可视化服务：http://{options.host}:{options.port}/")
    print("按 Ctrl+C 停止服务。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

