"""
Base Device Interface.

Defines the contract for device interactions, supporting both Mobile (Android/iOS)
and Desktop (macOS/Windows/Linux) platforms.
"""

from abc import ABC, abstractmethod
from typing import Any, Tuple, Optional
from dataclasses import dataclass


@dataclass
class AppInfo:
    """Application information."""

    package_name: str  # Bundle ID on macOS, Package Name on Android
    activity_name: Optional[str] = None  # Window Title on macOS, Activity on Android


class DeviceInterface(ABC):
    """Abstract base class for device interactions."""

    # --- Perception ---

    @abstractmethod
    def take_screenshot(self) -> Any:
        """
        Capture current screen content.
        Returns: PIL.Image or base64 string depending on implementation
        """
        pass

    @abstractmethod
    def get_current_app(self) -> AppInfo:
        """Get current foreground application info."""
        pass

    @abstractmethod
    def get_screen_size(self) -> Tuple[int, int]:
        """Get screen resolution (width, height)."""
        pass

    # --- Action Execution ---

    @abstractmethod
    def click(self, x: int, y: int, button: str = "left", double: bool = False) -> bool:
        """
        Click at coordinates.
        Args:
            x, y: Coordinates
            button: "left", "right", "middle"
            double: Whether to double click
        """
        pass

    @abstractmethod
    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 500) -> bool:
        """
        Swipe/Drag from (x1, y1) to (x2, y2).
        On desktop, this maps to Drag and Drop or Scroll.
        """
        pass

    @abstractmethod
    def type_text(self, text: str, enter: bool = True) -> bool:
        """Type text input."""
        pass

    @abstractmethod
    def press_key(self, key_code: str, modifiers: list[str] = None) -> bool:
        """
        Press a physical key or shortcut.
        Args:
            key_code: e.g., "enter", "c", "home"
            modifiers: e.g., ["cmd", "shift"]
        """
        pass

    @abstractmethod
    def home(self) -> bool:
        """Go to home screen / desktop."""
        pass

    @abstractmethod
    def back(self) -> bool:
        """Go back (Android) or equivalent."""
        pass
