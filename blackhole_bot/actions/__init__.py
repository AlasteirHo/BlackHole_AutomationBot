"""Actions: each class does one job in the game by reading screens and clicking."""
from .buyer import UpgradeBuyer
from .collapse import CollapseHandler
from .researcher import Researcher
from .unlocker import FeedUnlocker

__all__ = ["UpgradeBuyer", "CollapseHandler", "Researcher", "FeedUnlocker"]
