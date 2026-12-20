"""Small cancellable main-thread jobs for responsive Qt/VTK scene updates."""
from collections import OrderedDict
from time import perf_counter
from PyQt5.QtCore import QObject, QTimer, pyqtSignal


class SceneTask(QObject):
    finished = pyqtSignal(object, object)
    failed = pyqtSignal(object, str)

    def __init__(self, parent=None, cache_size=8):
        super().__init__(parent)
        self.cache = OrderedDict()
        self.cache_size = cache_size
        self.key = None
        self.iterator = None
        self.timer = QTimer(self)
        self.timer.setInterval(1)
        self.timer.timeout.connect(self.step)

    def request(self, key, factory):
        if key in self.cache:
            self.cancel()
            self.cache.move_to_end(key)
            return self.cache[key]
        if self.iterator is not None and key == self.key:
            return None
        self.cancel()
        self.key = key
        self.iterator = iter(factory())
        self.timer.start()
        return None

    def cancel(self):
        self.timer.stop()
        self.iterator = None
        self.key = None

    def step(self):
        # A modal progress update can process nested Qt events. Stop the timer
        # while advancing the generator, and honour cancellation/replacement.
        self.timer.stop()
        deadline = perf_counter() + 0.012
        key, iterator = self.key, self.iterator
        if iterator is None:
            return
        try:
            while perf_counter() < deadline:
                next(iterator)
                if self.iterator is not iterator:
                    return
            self.timer.start()
        except StopIteration as result:
            if self.iterator is not iterator:
                return
            self.cancel()
            self.cache[key] = result.value
            while len(self.cache) > self.cache_size:
                self.cache.popitem(last=False)
            self.finished.emit(key, result.value)
        except Exception as exc:
            if self.iterator is not iterator:
                return
            self.cancel()
            self.failed.emit(key, str(exc))
