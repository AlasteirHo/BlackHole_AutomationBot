"""Screen readers: each turns one part of a game capture into plain data. None of them click."""
from .center import COLLAPSE_BUTTON, CenterScreen
from .feed_sources import LEFT_PANEL_X1, FeedSourcesPanel
from .research import RESEARCH_SECTIONS, ResearchScreen, ResearchView
from .top_bar import TopBar
from .upgrades import Panel, Recommendation, UpgradePanel, find_gold_rows

__all__ = ["COLLAPSE_BUTTON", "CenterScreen", "LEFT_PANEL_X1", "FeedSourcesPanel", "RESEARCH_SECTIONS",
           "ResearchScreen", "ResearchView", "TopBar", "Panel", "Recommendation", "UpgradePanel",
           "find_gold_rows"]
