
import logging
import sys
import os
import time

import pytest

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


MacOSDevice = None
try:
    from omg_agent.core.agent.device.macos.executor import MacOSDevice  # type: ignore
except Exception:
    MacOSDevice = None

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def test_macos_device():
    if sys.platform != "darwin":
        pytest.skip("macOS-only test")
    if MacOSDevice is None:
        pytest.skip("macOS dependencies not available (pyobjc/pyautogui/PIL)")

    logger.info("Initializing MacOSDevice...")
    device = MacOSDevice()
    
    # 1. Test Perception
    logger.info("Testing Perception...")
    screen_size = device.get_screen_size()
    logger.info(f"Screen size: {screen_size}")
    
    current_app = device.get_current_app()
    logger.info(f"Current app: {current_app}")
    
    screenshot = device.take_screenshot()
    logger.info(f"Screenshot taken: {screenshot.size}, mode={screenshot.mode}")
    # Save for verification
    screenshot.save("test_screenshot.png")
    logger.info("Saved test_screenshot.png")
    
    # 2. Test Action Execution (Safe Mode)
    logger.info("Testing Action Execution (Safe Mode)...")
    
    # Move mouse in a square
    width, height = screen_size
    center_x, center_y = width // 2, height // 2
    
    logger.info("Performing mouse movement test...")
    # Move to center
    device.swipe(center_x, center_y, center_x + 100, center_y, duration_ms=500)
    device.swipe(center_x + 100, center_y, center_x + 100, center_y + 100, duration_ms=500)
    device.swipe(center_x + 100, center_y + 100, center_x, center_y + 100, duration_ms=500)
    device.swipe(center_x, center_y + 100, center_x, center_y, duration_ms=500)
    
    # Test typing (to stdout if possible, or just focus on terminal)
    # We won't actually click to avoid messing up the user's environment, 
    # just move mouse and maybe type "hello" if we are safe.
    # For safety, we will just log that we would type.
    # device.type_text("hello world", enter=False)
    
    logger.info("Test completed successfully.")

if __name__ == "__main__":
    test_macos_device()
