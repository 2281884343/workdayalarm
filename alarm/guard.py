"""崩溃兜底：确保任何异常退出都会在日志里留下痕迹。

托盘程序是后台常驻进程，用户看不到控制台；如果它因为未捕获异常、Tk 回调异常
或原生崩溃（ctypes/Tk 段错误）而退出，没有这些钩子时日志会直接断掉，
事后无法区分"被系统强杀"和"自己崩了"。这里统一记录到：

* ``logs/workday_alarm.log``：可读的异常摘要（滚动、1MB×3）；
* ``logs/crash.log``：完整的 traceback 与原生崩溃栈，追加写入、不滚动，
  便于事后核对。
"""

from __future__ import annotations

import faulthandler
import logging
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

_crash_stream: Any = None


def install_crash_handlers(crash_path: Path) -> None:
    """安装 sys/threading/faulthandler 三层兜底。"""
    global _crash_stream
    try:
        crash_path.parent.mkdir(parents=True, exist_ok=True)
        _crash_stream = open(crash_path, "a", encoding="utf-8", errors="replace")
        _crash_stream.write(f"\n===== 进程启动 {time.strftime('%Y-%m-%d %H:%M:%S')} pid={_pid()} =====\n")
        _crash_stream.flush()
        # 原生崩溃（段错误等）也能落盘，否则进程会无声消失
        faulthandler.enable(file=_crash_stream, all_threads=True)
    except Exception:  # pragma: no cover - 兜底失败不影响主流程
        log.debug("无法启用崩溃日志文件：%s", crash_path, exc_info=True)

    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook


def install_tk_excepthook(root: Any) -> None:
    """Tk 回调里的异常默认只打到 stderr（打包后等于丢失），这里改成写日志。"""

    def _report(exc: type[BaseException], value: BaseException, tb: Any) -> None:
        log.error("Tk 回调异常：%s", value, exc_info=(exc, value, tb))
        _write_crash("Tk 回调异常", value, tb)

    try:
        root.report_callback_exception = _report
    except Exception:  # pragma: no cover
        log.debug("无法接管 Tk 异常回调", exc_info=True)


def _pid() -> int:
    try:
        import os

        return os.getpid()
    except Exception:  # pragma: no cover
        return -1


def _write_crash(header: str, value: BaseException, tb: Any) -> None:
    if _crash_stream is None:
        return
    try:
        text = "".join(traceback.format_exception(type(value), value, tb))
        _crash_stream.write(f"\n----- {time.strftime('%Y-%m-%d %H:%M:%S')} {header} -----\n{text}")
        _crash_stream.flush()
    except Exception:  # pragma: no cover
        pass


def _excepthook(exc_type: type[BaseException], value: BaseException, tb: Any) -> None:
    if issubclass(exc_type, KeyboardInterrupt):  # pragma: no cover - 控制台调试
        sys.__excepthook__(exc_type, value, tb)
        return
    log.critical("未捕获异常，程序即将退出：%s", value, exc_info=(exc_type, value, tb))
    _write_crash("未捕获异常", value, tb)
    try:
        logging.shutdown()
    except Exception:  # pragma: no cover
        pass


def _thread_excepthook(args: Any) -> None:
    if args.exc_type is SystemExit:  # pragma: no cover
        return
    name = getattr(args.thread, "name", "?")
    log.error("线程 %s 未捕获异常：%s", name, args.exc_value, exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
    if args.exc_value is not None:
        _write_crash(f"线程 {name} 未捕获异常", args.exc_value, args.exc_traceback)
