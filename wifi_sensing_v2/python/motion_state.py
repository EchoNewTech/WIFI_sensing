"""Stabilizacja stanu ruchu – asymetryczny debounce (szybkie 0→1, wolniejsze 1→0)."""

import config


class MotionDebouncer:
    def __init__(
        self,
        confirm_frames: int = config.MOTION_CONFIRM_FRAMES,
        release_frames: int = config.MOTION_RELEASE_FRAMES,
    ):
        self.confirm_frames = max(1, confirm_frames)
        self.release_frames = max(1, release_frames)
        self.state = 0
        self._motion_streak = 0
        self._quiet_streak = 0

    def update(self, raw_prediction: int) -> int:
        if raw_prediction == 1:
            self._motion_streak += 1
            self._quiet_streak = 0
            if self.state == 0 and self._motion_streak >= self.confirm_frames:
                self.state = 1
        else:
            self._quiet_streak += 1
            self._motion_streak = 0
            if self.state == 1 and self._quiet_streak >= self.release_frames:
                self.state = 0
        return self.state

    def reset(self) -> None:
        self.state = 0
        self._motion_streak = 0
        self._quiet_streak = 0
