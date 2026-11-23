"""独立推理进度；不引入 ComfyUI。"""


class ProgressBar:
    def __init__(self, total):
        self.total = total
        self.current = 0

    def update_absolute(self, value):
        self.current = value
