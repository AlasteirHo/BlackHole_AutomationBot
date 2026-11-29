import json

from .config import STATE_FILE


class StateStore:
    """A small JSON file that keeps values between runs (e.g. Curvature left after research)."""

    def __init__(self, path=STATE_FILE):
        self.path = path

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def get(self, key, default=None):
        return self.load().get(key, default)

    def save(self, **values):
        try:
            state = self.load()
            state.update(values)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(state, f)
        except OSError:
            pass
