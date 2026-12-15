# -*- coding: utf-8 -*-
"""运行控制器：让执行中的任务支持暂停 / 继续 / 停止。"""

import threading
import time


class PauseSignal(Exception):
    """执行过程中收到暂停/停止指令，在安全点抛出，交由上层处理。

    与「每条数据开始前才检查」不同，checkpoint() 可以在一个操作的
    多个原子步骤之间调用，从而做到点击暂停后立刻停下，而不是等
    当前这条完整的改名/换头像流程跑完。
    """


class RunControl:
    """每个运行任务一个实例，执行循环在每条用例/数据前检查它。"""

    def __init__(self):
        self._paused = threading.Event()
        self.stopped = False

    def pause(self):
        self._paused.set()

    def resume(self):
        self._paused.clear()

    def stop(self):
        self.stopped = True
        self._paused.clear()   # 停止时释放暂停等待，避免线程卡死

    @property
    def paused(self):
        return self._paused.is_set()

    def wait(self):
        """暂停时阻塞等待；被 resume 或 stop 唤醒后返回。"""
        while self._paused.is_set() and not self.stopped:
            time.sleep(0.1)

    def checkpoint(self):
        """在原子操作之间调用；若已暂停或停止则抛出 PauseSignal。"""
        if self.stopped or self._paused.is_set():
            raise PauseSignal()
