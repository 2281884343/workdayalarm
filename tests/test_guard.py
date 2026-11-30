"""guard 模块单测：崩溃兜底钩子必须真的把异常写进日志/崩溃文件。"""

from __future__ import annotations

import contextlib
import io
import logging
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from alarm import guard


class CrashGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.crash = Path(self._tmp.name) / "logs" / "crash.log"
        self.stream = io.StringIO()
        self.handler = logging.StreamHandler(self.stream)
        self.handler.setLevel(logging.DEBUG)
        self.logger = logging.getLogger("alarm.guard")
        self._old_level = self.logger.level
        self.logger.setLevel(logging.DEBUG)
        self.logger.addHandler(self.handler)
        self._old_hooks = (sys.excepthook, threading.excepthook)
        guard.install_crash_handlers(self.crash)

    def tearDown(self) -> None:
        sys.excepthook, threading.excepthook = self._old_hooks
        self.logger.removeHandler(self.handler)
        self.logger.setLevel(self._old_level)
        if guard._crash_stream is not None:  # 关闭文件句柄，避免 Windows 上删不掉临时目录
            try:
                guard._crash_stream.close()
            finally:
                guard._crash_stream = None

    def test_crash_file_created_with_header(self) -> None:
        self.assertTrue(self.crash.is_file())
        text = self.crash.read_text(encoding="utf-8")
        self.assertIn("进程启动", text)

    def test_excepthook_writes_traceback(self) -> None:
        try:
            raise ValueError("boom")
        except ValueError:
            sys.excepthook(*sys.exc_info())
        text = self.crash.read_text(encoding="utf-8")
        self.assertIn("未捕获异常", text)
        self.assertIn("ValueError: boom", text)
        self.assertIn("未捕获异常，程序即将退出", self.stream.getvalue())

    def test_thread_excepthook_writes_traceback(self) -> None:
        def worker() -> None:
            raise RuntimeError("线程炸了")

        thread = threading.Thread(target=worker, name="probe")
        thread.start()
        thread.join()
        text = self.crash.read_text(encoding="utf-8")
        self.assertIn("probe", text)
        self.assertIn("RuntimeError: 线程炸了", text)
        self.assertIn("线程 probe 未捕获异常", self.stream.getvalue())

    def test_keyboard_interrupt_passthrough(self) -> None:
        try:
            raise KeyboardInterrupt()
        except KeyboardInterrupt:
            # 该分支会走 sys.__excepthook__ 打到 stderr，测试里静音
            with contextlib.redirect_stderr(io.StringIO()):
                sys.excepthook(*sys.exc_info())
        # 不应写入崩溃文件
        self.assertNotIn("KeyboardInterrupt", self.crash.read_text(encoding="utf-8"))

    def test_tk_hook_is_installed(self) -> None:
        class FakeRoot:
            report_callback_exception = None  # type: ignore[assignment]

        root = FakeRoot()
        guard.install_tk_excepthook(root)
        self.assertTrue(callable(root.report_callback_exception))
        try:
            raise KeyError("tk")
        except KeyError:
            root.report_callback_exception(*sys.exc_info())  # type: ignore[misc]
        self.assertIn("Tk 回调异常", self.stream.getvalue())


if __name__ == "__main__":
    unittest.main()
