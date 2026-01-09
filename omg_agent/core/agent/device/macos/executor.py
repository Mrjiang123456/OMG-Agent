"""
macOS Device Implementation.

Uses PyObjC (Quartz) for high-performance screen capture and system events.
Uses pyautogui for high-level input simulation (optional, can be replaced by Quartz events).
"""

import logging
import base64
import io
import time
from typing import Tuple, Optional, Any
from dataclasses import dataclass

# Third-party dependencies
try:
    from PIL import Image
    import Quartz
    import AppKit
    import pyautogui
    import ApplicationServices
except ImportError:
    # Handle missing dependencies gracefully during development
    Image = None
    Quartz = None
    AppKit = None
    pyautogui = None
    ApplicationServices = None

import re
import math

from ..base import DeviceInterface, AppInfo

logger = logging.getLogger(__name__)


class MacOSDevice(DeviceInterface):
    """macOS device implementation using native APIs."""

    def __init__(self, display_id: Optional[int] = None):
        if Quartz is None or pyautogui is None:
            raise ImportError(
                "Missing dependencies for MacOSDevice. "
                "Please install: pyobjc-framework-Quartz, pyobjc-framework-Cocoa, pyautogui, pillow"
            )

        # Configure pyautogui
        pyautogui.FAILSAFE = False  # Disable fail-safe to allow edge operation

        # Initialize screen info
        self._display_id = display_id
        self._scale_factor = 1.0
        self._screen_origin = (0, 0) # (x, y) of the target display origin
        self._screen_width = 0
        self._screen_height = 0

        # Coordinate mapping between screenshot-space (logical points, top-left origin)
        # and Quartz/AX system event-space (may be pixels and/or y-flipped on some setups).
        self._event_uses_pixels: bool = False
        self._event_flip_y: bool = False
        
        # Initialize screen metrics
        self._update_screen_metrics()

    def _update_screen_metrics(self):
        """Update screen size, origin, and scale factor."""
        try:
            if self._display_id is None:
                self._display_id = Quartz.CGMainDisplayID()
            
            # Get bounds (contains origin and logical size)
            bounds = Quartz.CGDisplayBounds(self._display_id)
            self._screen_origin = (int(bounds.origin.x), int(bounds.origin.y))
            self._screen_width = int(bounds.size.width)
            self._screen_height = int(bounds.size.height)

            # Calculate scale factor
            mode = Quartz.CGDisplayCopyDisplayMode(self._display_id)
            pixel_width = Quartz.CGDisplayModeGetPixelWidth(mode)
            
            if self._screen_width > 0:
                self._scale_factor = pixel_width / self._screen_width
            else:
                self._scale_factor = 1.0

            # Detect mapping quirks (Retina scale / y-axis flip)
            self._detect_event_coordinate_mapping()

            logger.info(
                "MacOS Screen: ID=%s, Logical=%sx%s, Origin=%s, Scale=%s, EventPixels=%s, EventFlipY=%s"
                % (
                    self._display_id,
                    self._screen_width,
                    self._screen_height,
                    self._screen_origin,
                    self._scale_factor,
                    self._event_uses_pixels,
                    self._event_flip_y,
                )
            )
            
        except Exception as e:
            logger.error(f"Failed to update screen metrics: {e}")
            self._scale_factor = 1.0
            self._screen_width, self._screen_height = pyautogui.size()
            self._screen_origin = (0, 0)

            self._event_uses_pixels = False
            self._event_flip_y = False

    def set_display(self, display_id: int):
        """Switch to a different display."""
        if self._display_id != display_id:
            self._display_id = display_id
            self._update_screen_metrics()

    @staticmethod
    def list_displays() -> list[dict]:
        """List all available displays with names and IDs."""
        displays = []
        (err, active_displays, count) = Quartz.CGGetActiveDisplayList(10, None, None)
        if err == 0:
            for i in range(count):
                disp_id = active_displays[i]
                bounds = Quartz.CGDisplayBounds(disp_id)
                is_main = disp_id == Quartz.CGMainDisplayID()
                name = f"Display {i+1} ({int(bounds.size.width)}x{int(bounds.size.height)})"
                if is_main:
                    name += " [Main]"
                displays.append({
                    "id": disp_id,
                    "name": name,
                    "rect": (int(bounds.origin.x), int(bounds.origin.y), int(bounds.size.width), int(bounds.size.height)),
                    "is_main": is_main
                })
        return displays

    @staticmethod
    def get_window_id_at_point(x: int, y: int) -> Optional[int]:
        """Find the ID of the window at global point (x, y)."""
        options = Quartz.kCGWindowListOptionOnScreenOnly
        window_list = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID)
        for window in window_list:
            bounds = window.get('kCGWindowBounds', {})
            # Bounds are dict with X, Y, Width, Height
            wx, wy = bounds.get('X', 0), bounds.get('Y', 0)
            ww, wh = bounds.get('Width', 0), bounds.get('Height', 0)
            if wx <= x <= wx + ww and wy <= y <= wy + wh:
                # Exclude desktop and system elements if possible
                if window.get('kCGWindowLayer', 0) == 0: # Standard window layer
                    return window.get('kCGWindowNumber')
        return None

    @staticmethod
    def get_own_window_id() -> Optional[int]:
        """Find the window ID of the current process."""
        import os
        pid = os.getpid()
        options = Quartz.kCGWindowListOptionOnScreenOnly
        window_list = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID)
        if not window_list:
            return None
        for window in window_list:
            if window.get('kCGWindowOwnerPID') == pid:
                # Standard window layer is 0
                if window.get('kCGWindowLayer', 0) == 0:
                    return window.get('kCGWindowNumber')
        return None

    @staticmethod
    def find_display_for_point(x: int, y: int) -> Optional[int]:
        """Find the display ID containing the given global logical point."""
        (err, display_id, count) = Quartz.CGGetDisplaysWithPoint((x, y), 1, None, None)
        if err == 0 and count > 0:
            return display_id[0]
        return None

    def _detect_event_coordinate_mapping(self) -> None:
        """Detect Quartz event coordinate unit (points vs pixels) and y-axis direction.

        We compare mouse position reported by:
        - pyautogui.position(): typically in logical points with top-left origin
        - Quartz.CGEventGetLocation(): Quartz event-space

        On some setups (Retina / different APIs) Quartz can be pixel-based and/or use a
        bottom-left origin. If we don't align these, clicks can be significantly off.
        """
        if Quartz is None or pyautogui is None:
            return

        try:
            cg_loc = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
            pg_x, pg_y = pyautogui.position()

            scale = float(self._scale_factor or 1.0)
            h = float(self._screen_height or 0)

            # Candidate mappings from screenshot-space(point, top-left) -> Quartz event-space
            candidates: list[tuple[bool, bool, float, float]] = []
            # (uses_pixels, flip_y, expected_x, expected_y)
            candidates.append((False, False, float(pg_x), float(pg_y)))
            candidates.append((False, True, float(pg_x), max(0.0, h - float(pg_y))))
            candidates.append((True, False, float(pg_x) * scale, float(pg_y) * scale))
            candidates.append((True, True, float(pg_x) * scale, max(0.0, (h - float(pg_y)) * scale)))

            best: tuple[bool, bool] | None = None
            best_dist: float | None = None
            for uses_pixels, flip_y, ex, ey in candidates:
                dx = float(cg_loc.x) - ex
                dy = float(cg_loc.y) - ey
                dist = (dx * dx + dy * dy) ** 0.5
                if best_dist is None or dist < best_dist:
                    best_dist = dist
                    best = (uses_pixels, flip_y)

            # Only accept if reasonably close; otherwise keep conservative defaults.
            if best is not None and best_dist is not None and best_dist <= 50.0:
                self._event_uses_pixels, self._event_flip_y = best
            else:
                self._event_uses_pixels = False
                self._event_flip_y = False
        except Exception as e:
            logger.debug(f"Failed to detect event coordinate mapping: {e}")

    def debug_coordinate_mapping_error(self) -> float:
        """Return the current mapping error in pixels/points (Euclidean distance).

        This compares the Quartz-reported mouse location against the location predicted
        by the current mapping configuration.

        A near-zero value indicates screenshot-space <-> event-space alignment is correct.
        """
        if Quartz is None or pyautogui is None:
            return 0.0

        try:
            cg_loc = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
            pg_x, pg_y = pyautogui.position()
            pred_x, pred_y = self._screenshot_to_system_coords(int(pg_x), int(pg_y))
            dx = float(cg_loc.x) - float(pred_x)
            dy = float(cg_loc.y) - float(pred_y)
            return float((dx * dx + dy * dy) ** 0.5)
        except Exception:
            return 0.0

    def _screenshot_to_system_coords(self, x: int, y: int) -> Tuple[int, int]:
        """Convert screenshot-space (logical points, top-left) to Quartz/AX system coords."""
        sx = float(x)
        sy = float(y)

        # Apply y-flip in point-space if needed (top-left -> bottom-left)
        if self._event_flip_y:
            sy = float(self._screen_height) - sy

        # Apply origin in point-space
        sx += float(self._screen_origin[0])
        sy += float(self._screen_origin[1])

        # Convert to pixels if needed
        if self._event_uses_pixels:
            scale = float(self._scale_factor or 1.0)
            sx *= scale
            sy *= scale

        return int(round(sx)), int(round(sy))

    def _system_to_screenshot_point(self, x: int, y: int) -> Tuple[int, int]:
        """Convert Quartz/AX system coords back to screenshot-space (logical points, top-left)."""
        fx = float(x)
        fy = float(y)

        if self._event_uses_pixels:
            scale = float(self._scale_factor or 1.0)
            if scale > 0:
                fx /= scale
                fy /= scale

        # Remove origin in point-space
        fx -= float(self._screen_origin[0])
        fy -= float(self._screen_origin[1])

        if self._event_flip_y:
            fy = float(self._screen_height) - fy

        return int(round(fx)), int(round(fy))

    def _system_to_screenshot_frame(self, x: float, y: float, w: float, h: float) -> Tuple[int, int, int, int]:
        """Convert an AX frame in system coords into screenshot-space frame."""
        # Convert size
        fw = float(w)
        fh = float(h)
        if self._event_uses_pixels:
            scale = float(self._scale_factor or 1.0)
            if scale > 0:
                fw /= scale
                fh /= scale

        sw = int(round(fw))
        sh = int(round(fh))

        # Convert origin
        sx, sy = self._system_to_screenshot_point(int(round(x)), int(round(y)))

        # If system origin is bottom-left-like, the AX y is typically the element's bottom edge.
        # Convert to top-left by subtracting height.
        if self._event_flip_y:
            sy = int(round(sy - sh))

        return sx, sy, sw, sh
    
    def _get_main_screen_size(self) -> Tuple[int, int]:
        return self._screen_width, self._screen_height

    # --- Perception ---

    def take_screenshot(self, exclude_window_id: Optional[int] = None) -> Image.Image:
        """
        Capture targeted display using Quartz.
        Returns PIL Image (resized to Logical Resolution).
        
        Args:
            exclude_window_id: Optional window ID to exclude from capture (e.g. the GUI itself).
        """
        # Get targeted display bounds
        bounds = Quartz.CGDisplayBounds(self._display_id)

        # Create screenshot of the display
        if exclude_window_id is not None:
            # Use OptionExcludeWindow to hide the GUI from its own screenshot
            # Use getattr to safely access constant which might be missing in some pyobjc versions
            exclude_opt = getattr(Quartz, 'kCGWindowListOptionExcludeWindow', 0)
            if not exclude_opt:
                # Fallback to standard capture if constant is missing
                image_ref = Quartz.CGWindowListCreateImage(
                    bounds,
                    Quartz.kCGWindowListOptionOnScreenOnly,
                    Quartz.kCGNullWindowID,
                    Quartz.kCGWindowImageDefault,
                )
            else:
                image_ref = Quartz.CGWindowListCreateImage(
                    bounds,
                    Quartz.kCGWindowListOptionOnScreenOnly | exclude_opt,
                    exclude_window_id,
                    Quartz.kCGWindowImageDefault,
                )
        else:
            image_ref = Quartz.CGWindowListCreateImage(
                bounds,
                Quartz.kCGWindowListOptionOnScreenOnly,
                Quartz.kCGNullWindowID,
                Quartz.kCGWindowImageDefault,
            )

        if image_ref is None:
            raise RuntimeError("Failed to capture screenshot via Quartz for display %s" % self._display_id)

        # Convert CGImage to PIL Image
        width = Quartz.CGImageGetWidth(image_ref)
        height = Quartz.CGImageGetHeight(image_ref)
        bytes_per_row = Quartz.CGImageGetBytesPerRow(image_ref)

        pixel_data = Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(image_ref))

        # Create PIL Image from raw data (BGRA)
        img = Image.frombuffer("RGBA", (width, height), pixel_data, "raw", "BGRA", bytes_per_row, 1)

        # Update metrics (scaling can change)
        self._screen_width = int(bounds.size.width)
        self._screen_height = int(bounds.size.height)
        self._screen_origin = (int(bounds.origin.x), int(bounds.origin.y))
        
        if self._screen_width > 0:
            self._scale_factor = width / self._screen_width

        # Convert to RGB (drop alpha)
        img = img.convert("RGB")
        
        # macOS display coordinate system is based on Points (Logical Size).
        # Retinas have a scale factor (e.g. 2.0), so pixel size is 2x logical size.
        # We resize the screenshot to the Logical Size so that coordinates predicted by VLM
        # (which sees this resized image) map 1:1 to system Points for mouse events.
        
        logical_w = self._screen_width
        logical_h = self._screen_height
        
        if width != logical_w or height != logical_h:
            # Use LANCZOS for high quality downsampling
            img = img.resize((logical_w, logical_h), Image.Resampling.LANCZOS)
            
        return img

    def get_current_app(self) -> AppInfo:
        """Get frontmost application info using NSWorkspace."""
        workspace = AppKit.NSWorkspace.sharedWorkspace()
        front_app = workspace.frontmostApplication()

        if front_app:
            return AppInfo(
                package_name=front_app.bundleIdentifier() or "unknown",
                activity_name=front_app.localizedName(),
            )
        return AppInfo(package_name="unknown")

    def get_screen_size(self) -> Tuple[int, int]:
        return self._screen_width, self._screen_height

    # --- Perception (AX) ---

    def dump_hierarchy(self) -> str:
        """Dump UI hierarchy using Accessibility API.
        
        Now includes a list of all visible windows to help the agent manage multiple apps.
        """
        output_lines = []

        # 1. Add running apps info
        try:
            apps = self.list_running_apps()
            if apps:
                output_lines.append(f"Running Apps: {apps}")
                output_lines.append("-" * 40)
        except Exception as e:
            logger.warning(f"Failed to list apps in dump: {e}")

        if ApplicationServices is None:
            output_lines.append("Error: ApplicationServices not available")
            return "\n".join(output_lines)

        try:
            # 2. List visible windows across the system
            # This helps the agent see what's available even if not focused
            system_wide = ApplicationServices.AXUIElementCreateSystemWide()
            
            # Get all windows of all apps
            # For performance and clarity, we'll list window titles first
            output_lines.append("Visible Windows:")
            workspace = AppKit.NSWorkspace.sharedWorkspace()
            for app in workspace.runningApplications():
                if app.activationPolicy() == AppKit.NSApplicationActivationPolicyRegular:
                    app_ref = ApplicationServices.AXUIElementCreateApplication(app.processIdentifier())
                    err, windows = ApplicationServices.AXUIElementCopyAttributeValue(
                        app_ref, ApplicationServices.kAXWindowsAttribute, None
                    )
                    if err == 0 and windows:
                        for win in windows:
                            err_t, title = ApplicationServices.AXUIElementCopyAttributeValue(
                                win, ApplicationServices.kAXTitleAttribute, None
                            )
                            if err_t == 0 and title:
                                # Get window position
                                err_p, pos = ApplicationServices.AXUIElementCopyAttributeValue(
                                    win, ApplicationServices.kAXPositionAttribute, None
                                )
                                pos_str = ""
                                if err_p == 0:
                                    # pos is a CFTypeRef representing a CGPoint
                                    # We need to extract x and y
                                    try:
                                        m = re.search(r"x[:=]\s*([\d\.]+).*?y[:=]\s*([\d\.]+)", str(pos), re.IGNORECASE)
                                        if not m:
                                            m = re.search(r"\{\s*([\d\.]+)\s*,\s*([\d\.]+)\s*\}", str(pos))
                                        
                                        if m:
                                            wx, wy = float(m.group(1)), float(m.group(2))
                                            # Get size as well
                                            err_s, size = ApplicationServices.AXUIElementCopyAttributeValue(
                                                win, ApplicationServices.kAXSizeAttribute, None
                                            )
                                            ww, wh = 0, 0
                                            if err_s == 0:
                                                m_s = re.search(r"w[:=]\s*([\d\.]+).*?h[:=]\s*([\d\.]+)", str(size), re.IGNORECASE)
                                                if not m_s:
                                                    m_s = re.search(r"\{\s*([\d\.]+)\s*,\s*([\d\.]+)\s*\}", str(size))
                                                if m_s:
                                                    ww, wh = float(m_s.group(1)), float(m_s.group(2))
                                            
                                            # Convert to screenshot-space
                                            sx, sy, sw, sh = self._system_to_screenshot_frame(wx, wy, ww, wh)
                                            
                                            # Only show if it's on the current display (intersects with it)
                                            if (0 <= sx < self._screen_width or 0 <= sx + sw <= self._screen_width) and \
                                               (0 <= sy < self._screen_height or 0 <= sy + sh <= self._screen_height):
                                                pos_str = f" at [{sx}, {sy}, {sw}, {sh}]"
                                            else:
                                                pos_str = " (on another display)"
                                    except Exception as e:
                                        logger.debug(f"Failed to parse window pos: {e}")
                                
                                output_lines.append(f"  - [{app.localizedName()}] '{title}'{pos_str}")
            
            output_lines.append("-" * 40)

            # 3. Dump focused element tree (existing logic)
            # Get focused app
            err, focused_app = ApplicationServices.AXUIElementCopyAttributeValue(
                system_wide, ApplicationServices.kAXFocusedApplicationAttribute, None
            )
            if err == 0:
                err, app_name = ApplicationServices.AXUIElementCopyAttributeValue(
                    focused_app, ApplicationServices.kAXTitleAttribute, None
                )
                output_lines.append(f"Active App: {app_name}")
                
                err, focused_window = ApplicationServices.AXUIElementCopyAttributeValue(
                    focused_app, ApplicationServices.kAXFocusedWindowAttribute, None
                )
                if err == 0:
                    output_lines.append(self._dump_element(focused_window, depth=0))
                else:
                    output_lines.append("(No focused window in active app)")
            
            return "\n".join(output_lines)

        except Exception as e:
            output_lines.append(f"Error dumping hierarchy: {e}")
            return "\n".join(output_lines)

    def _dump_element(self, element, depth=0, max_depth=5) -> str:
        if depth > max_depth:
            return ""

        try:
            # Get Role
            err, role = ApplicationServices.AXUIElementCopyAttributeValue(
                element, ApplicationServices.kAXRoleAttribute, None
            )
            if err != 0:
                return ""

            # Get Title/Value/Description
            info_parts = []

            err, title = ApplicationServices.AXUIElementCopyAttributeValue(
                element, ApplicationServices.kAXTitleAttribute, None
            )
            if err == 0 and title:
                info_parts.append(f"'{title}'")

            err, value = ApplicationServices.AXUIElementCopyAttributeValue(
                element, ApplicationServices.kAXValueAttribute, None
            )
            if err == 0 and value:
                info_parts.append(f"Value: {value}")

            err, description = ApplicationServices.AXUIElementCopyAttributeValue(
                element, ApplicationServices.kAXDescriptionAttribute, None
            )
            if err == 0 and description:
                info_parts.append(f"Desc: {description}")

            # Get Position & Size
            err, pos_val = ApplicationServices.AXUIElementCopyAttributeValue(
                element, ApplicationServices.kAXPositionAttribute, None
            )
            err2, size_val = ApplicationServices.AXUIElementCopyAttributeValue(
                element, ApplicationServices.kAXSizeAttribute, None
            )

            # Parse coordinates (AX system coords)
            lx, ly, lw, lh = 0, 0, 0, 0

            if err == 0:
                # Regex parse: x:1420.000000 y:852.000000
                pos_str = str(pos_val)
                m = re.search(r"x[:=]\s*([\d\.]+).*?y[:=]\s*([\d\.]+)", pos_str, re.IGNORECASE)
                if not m:
                    # Try {x, y} format
                    m = re.search(r"\{\s*([\d\.]+)\s*,\s*([\d\.]+)\s*\}", pos_str)
                if m:
                    lx, ly = float(m.group(1)), float(m.group(2))

            if err2 == 0:
                # Regex parse: w:338.000000 h:20.000000
                size_str = str(size_val)
                m = re.search(r"w[:=]\s*([\d\.]+).*?h[:=]\s*([\d\.]+)", size_str, re.IGNORECASE)
                if not m:
                    m = re.search(r"\{\s*([\d\.]+)\s*,\s*([\d\.]+)\s*\}", size_str)
                if m:
                    lw, lh = float(m.group(1)), float(m.group(2))

            # Convert AX frame into screenshot-space so coordinates match the screenshot the model sees.
            px, py, pw, ph = self._system_to_screenshot_frame(lx, ly, lw, lh)
            
            # Normalize coordinates to 0-1000 for the LLM protocol
            if self._screen_width > 0 and self._screen_height > 0:
                nx = int((px / self._screen_width) * 1000)
                ny = int((py / self._screen_height) * 1000)
                nw = int((pw / self._screen_width) * 1000)
                nh = int((ph / self._screen_height) * 1000)
                if nw > 0 and nh > 0:
                    info_parts.append(f"Frame: [{nx}, {ny}, {nw}, {nh}]")
            elif pw > 0 and ph > 0:
                info_parts.append(f"Frame: [{px}, {py}, {pw}, {ph}]")

            indent = "  " * depth
            line = f"{indent}- {role}: " + ", ".join(info_parts)

            output = [line]

            # Children
            err, children = ApplicationServices.AXUIElementCopyAttributeValue(
                element, ApplicationServices.kAXChildrenAttribute, None
            )
            if err == 0 and children:
                for child in children:
                    output.append(self._dump_element(child, depth + 1, max_depth))

            return "\n".join([o for o in output if o])

        except Exception:
            return ""

    # --- Action Execution ---
    # Note: We assume coordinates are already in Logical Points (from screenshot)

    def _to_logical_coords(self, x: int, y: int) -> Tuple[int, int]:
        """Convert normalized (or absolute logical) coordinates to absolute logical point coordinates."""
        # Our macOS screenshot covers the WHOLE logical desktop if correctly implemented, 
        # but usually it's just the main display bounds. 
        # Current implementation in take_screenshot captures bounds of CGMainDisplayID.
        
        # If coordinates come from a 0-1000 system, ActionHandler has already converted them 
        # to absolute pixels based on the screenshot size (which is Logical Resolution of main display).
        # Since the main display origin is typically (0,0), and Quartz events use global logical coordinates,
        # we just ensure we handle the origin correctly.
        lx = x + self._screen_origin[0]
        ly = y + self._screen_origin[1]
        return lx, ly

    def _to_system_coords(self, x: int, y: int) -> Tuple[int, int]:
        """Convert screenshot-space coordinates to Quartz/AX system coords."""
        return self._screenshot_to_system_coords(x, y)

    def _snap_to_element(self, x: int, y: int, threshold: int = 40) -> Tuple[int, int]:
        """
        Attempt to snap coordinates to the center of the nearest UI element.
        
        Args:
            x, y: System coordinates (same space used by AX hit-testing).
            threshold: Max distance (pixels) to snap.
            
        Returns:
            (new_x, new_y) if snapped, else (x, y).
        """
        if ApplicationServices is None:
            return x, y

        try:
            # Create System Wide Element
            system_wide = ApplicationServices.AXUIElementCreateSystemWide()
            
            # 1. Try direct hit test
            err, element = ApplicationServices.AXUIElementCopyElementAtPosition(
                system_wide, x, y, None
            )
            
            # 2. If no meaningful element, try searching near the point
            # (Sometimes VLM points are slightly off target icons)
            if err != 0 or not element or self._is_ignored_element(element):
                for r in range(5, threshold + 1, 10):
                    # Check 8 points around the circle
                    for dx, dy in [(r,0), (-r,0), (0,r), (0,-r), (r,r), (r,-r), (-r,r), (-r,-r)]:
                        err_n, el_n = ApplicationServices.AXUIElementCopyElementAtPosition(
                            system_wide, x + dx, y + dy, None
                        )
                        if err_n == 0 and el_n and not self._is_ignored_element(el_n):
                            element = el_n
                            break
                    if element and not self._is_ignored_element(element):
                        break

            if not element:
                return x, y

            # Get Role for logging
            err_role, role = ApplicationServices.AXUIElementCopyAttributeValue(
                element, ApplicationServices.kAXRoleAttribute, None
            )
            if self._is_ignored_element(element):
                # Don't snap to huge backgrounds or windows
                return x, y

            # Get Position & Size
            err_pos, pos_val = ApplicationServices.AXUIElementCopyAttributeValue(
                element, ApplicationServices.kAXPositionAttribute, None
            )
            err_size, size_val = ApplicationServices.AXUIElementCopyAttributeValue(
                element, ApplicationServices.kAXSizeAttribute, None
            )
            
            if err_pos != 0 or err_size != 0:
                return x, y

            px, py, pw, ph = 0.0, 0.0, 0.0, 0.0
            pos_str = str(pos_val)
            size_str = str(size_val)
            
            m_pos = re.search(r"x[:=]\s*([\d\.]+).*?y[:=]\s*([\d\.]+)", pos_str, re.IGNORECASE)
            if not m_pos:
                m_pos = re.search(r"\{\s*([\d\.]+)\s*,\s*([\d\.]+)\s*\}", pos_str)
            if m_pos:
                px, py = float(m_pos.group(1)), float(m_pos.group(2))
            
            m_size = re.search(r"w[:=]\s*([\d\.]+).*?h[:=]\s*([\d\.]+)", size_str, re.IGNORECASE)
            if not m_size:
                m_size = re.search(r"\{\s*([\d\.]+)\s*,\s*([\d\.]+)\s*\}", size_str)
            if m_size:
                pw, ph = float(m_size.group(1)), float(m_size.group(2))
            
            if pw <= 0 or ph <= 0:
                return x, y

            # Calculate Center
            cx = px + pw / 2
            cy = py + ph / 2
            
            # Calculate Distance
            dist = math.sqrt((x - cx)**2 + (y - cy)**2)
            
            # Decision logic:
            # - Small icons/buttons: always snap if within range.
            # - Large areas: only snap if the original point was already near center.
            if pw < 100 and ph < 100:
                if dist <= threshold:
                    logger.info(f"Snapped to {role} at ({int(cx)}, {int(cy)}) dist={dist:.1f}, size={int(pw)}x{int(ph)}")
                    return int(cx), int(cy)
            elif dist < threshold / 2:
                # Large element but we are very close to center already
                return int(cx), int(cy)

            return x, y

        except Exception as e:
            logger.warning(f"Snap failed: {e}")
            return x, y

    def _is_ignored_element(self, element) -> bool:
        """Check if an element should be ignored for snapping (e.g. background, window)."""
        try:
            err, role = ApplicationServices.AXUIElementCopyAttributeValue(
                element, ApplicationServices.kAXRoleAttribute, None
            )
            if err == 0:
                # Ignore very large container roles
                ignored = ["AXWindow", "AXScrollArea", "AXGroup", "AXSplitGroup", "AXUnknown"]
                if role in ignored:
                    # Also check size; if it's smaller than a typical screen section, it might be a meaningful group
                    err_size, size_val = ApplicationServices.AXUIElementCopyAttributeValue(
                        element, ApplicationServices.kAXSizeAttribute, None
                    )
                    if err_size == 0:
                        size_str = str(size_val)
                        m = re.search(r"w[:=]\s*([\d\.]+).*?h[:=]\s*([\d\.]+)", size_str, re.IGNORECASE)
                        if m and float(m.group(1)) > self._screen_width * 0.8 and float(m.group(2)) > self._screen_height * 0.8:
                            return True # It's a full-screen container
                return False
            return True
        except:
            return True

    def _quartz_click(self, x: int, y: int, button: str = "left", clicks: int = 1) -> bool:
        """Perform click using Quartz events (more precise than pyautogui)."""
        try:
            # Map button
            btn_down = Quartz.kCGEventLeftMouseDown
            btn_up = Quartz.kCGEventLeftMouseUp
            btn_code = Quartz.kCGMouseButtonLeft
            
            if button == "right":
                btn_down = Quartz.kCGEventRightMouseDown
                btn_up = Quartz.kCGEventRightMouseUp
                btn_code = Quartz.kCGMouseButtonRight
            
            # Create mouse move event
            mouse_move = Quartz.CGEventCreateMouseEvent(
                None, Quartz.kCGEventMouseMoved, (x, y), btn_code
            )
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, mouse_move)
            
            # Wait for mouse move to be registered
            time.sleep(0.02)
            
            # Perform clicks
            for i in range(clicks):
                mouse_down = Quartz.CGEventCreateMouseEvent(
                    None, btn_down, (x, y), btn_code
                )
                mouse_up = Quartz.CGEventCreateMouseEvent(
                    None, btn_up, (x, y), btn_code
                )
                
                # Set click count
                # Click State should be 1 for first click, 2 for second click, etc.
                current_click = i + 1
                Quartz.CGEventSetIntegerValueField(mouse_down, Quartz.kCGMouseEventClickState, current_click)
                Quartz.CGEventSetIntegerValueField(mouse_up, Quartz.kCGMouseEventClickState, current_click)

                Quartz.CGEventPost(Quartz.kCGHIDEventTap, mouse_down)
                Quartz.CGEventPost(Quartz.kCGHIDEventTap, mouse_up)
                
            return True
        except Exception as e:
            logger.error(f"Quartz click failed: {e}")
            return False

    def _ax_press_at(self, x: int, y: int) -> bool:
        """
        Attempt to press element at (x, y) using Accessibility API.
        This is more reliable than coordinate-based clicking.
        """
        if ApplicationServices is None:
            return False

        try:
            # Create System Wide Element
            system_wide = ApplicationServices.AXUIElementCreateSystemWide()
            
            # Hit test to find element
            # Note: x, y must be in the same coordinate space used by AX hit-testing
            err, element = ApplicationServices.AXUIElementCopyElementAtPosition(
                system_wide, x, y, None
            )
            
            if err != 0 or not element:
                return False

            # Check if element supports Press action
            # Note: kAXPressAction is standard for buttons
            # We can also try to list actions, but Press is the most common for interaction
            
            # Perform Press Action
            err = ApplicationServices.AXUIElementPerformAction(
                element, ApplicationServices.kAXPressAction
            )
            
            if err == 0:
                return True
                
            return False
            
        except Exception as e:
            # logger.warning(f"AX Press failed at ({x}, {y}): {e}")
            return False

    def _ax_press_near(self, x: int, y: int, radius: int = 20, step: int = 5) -> bool:
        """
        Search for a pressable element near (x, y) using spiral/grid search.
        """
        # Center first
        if self._ax_press_at(x, y):
            logger.info(f"AX Press hit at ({x}, {y})")
            return True
            
        # Spiral/Grid search
        for r in range(step, radius + 1, step):
            # Simple grid around the center
            for dx in range(-r, r + 1, step):
                for dy in range(-r, r + 1, step):
                    # Skip inner checked area roughly
                    if abs(dx) < r and abs(dy) < r:
                        continue
                        
                    if self._ax_press_at(x + dx, y + dy):
                        logger.info(f"AX Press hit at ({x+dx}, {y+dy}) (adjusted from {x}, {y})")
                        return True
                        
        return False

    def click(self, x: int, y: int, button: str = "left", double: bool = False) -> bool:
        try:
            # x, y provided by agent are local coordinates on the captured screenshot.
            # 1) Calculate global logical points for visual feedback (pyautogui)
            gx, gy = self._to_logical_coords(x, y)
            
            # 2) Calculate system coordinates for Quartz/AX (may be pixels or flipped)
            sys_x, sys_y = self._to_system_coords(x, y)
            
            logger.info(f"Click request local({x}, {y}) -> Global({gx}, {gy}) -> System ({sys_x}, {sys_y})")

            # Visual feedback: Move mouse to target global logical points
            pyautogui.moveTo(gx, gy, duration=0.2)

            # 3) Snap to nearest element center using hit-testing (system coords)
            tx, ty = self._snap_to_element(sys_x, sys_y, threshold=40)
            if (tx, ty) != (sys_x, sys_y):
                # Update visual cursor if snapped to an element center
                # We need to convert snapped system coords back to global logical points
                # If EventPixels=False and EventFlipY=False, then snap_x, snap_y ARE global logical points.
                # Let's use our helper to be safe.
                px_snap, py_snap = self._system_to_screenshot_point(tx, ty)
                gx_snap, gy_snap = self._to_logical_coords(px_snap, py_snap)
                
                logger.info(f"Click snapped (system): ({sys_x}, {sys_y}) -> ({tx}, {ty}) (global: {gx_snap}, {gy_snap})")
                pyautogui.moveTo(gx_snap, gy_snap, duration=0.1)

            # 4) Physical click simulation via Quartz (precise, posts event to the system)
            clicks = 2 if double else 1
            if self._quartz_click(tx, ty, button, clicks):
                return True

            # 5) Attempt AX Press as fallback
            if self._ax_press_at(tx, ty):
                return True

            # 6) Final fallback: pyautogui
            # Note: pyautogui click uses current mouse position or global logical points.
            pyautogui.click(gx, gy, button=button, clicks=clicks)
            return True
        except Exception as e:
            logger.error(f"Click failed: {e}")
            return False

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 500) -> bool:
        try:
            lx1, ly1 = self._to_system_coords(x1, y1)
            lx2, ly2 = self._to_system_coords(x2, y2)

            # Quartz Drag implementation
            btn_code = Quartz.kCGMouseButtonLeft
            
            # Mouse down at start
            mouse_down = Quartz.CGEventCreateMouseEvent(
                None, Quartz.kCGEventLeftMouseDown, (lx1, ly1), btn_code
            )
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, mouse_down)
            
            # Drag to end (simple linear interpolation could be added here for smoothness)
            time.sleep(duration_ms / 1000.0) # Simulate duration
            
            mouse_drag = Quartz.CGEventCreateMouseEvent(
                None, Quartz.kCGEventLeftMouseDragged, (lx2, ly2), btn_code
            )
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, mouse_drag)
            
            # Mouse up at end
            mouse_up = Quartz.CGEventCreateMouseEvent(
                None, Quartz.kCGEventLeftMouseUp, (lx2, ly2), btn_code
            )
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, mouse_up)
            
            return True
        except Exception as e:
            logger.error(f"Drag failed: {e}")
            # Fallback
            return False

    def scroll(self, x: int, y: int, dx: int, dy: int) -> bool:
        try:
            lx, ly = self._to_system_coords(x, y)
            
            # Move mouse first
            mouse_move = Quartz.CGEventCreateMouseEvent(
                None, Quartz.kCGEventMouseMoved, (lx, ly), Quartz.kCGMouseButtonLeft
            )
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, mouse_move)
            
            # Create scroll event
            # dy > 0 is up (content moves down), dy < 0 is down
            # Quartz kCGEventScrollWheel: delta1 is Y (vertical), delta2 is X (horizontal)
            # Standard: positive delta is up/left
            
            # Note: PyAutoGUI scroll(dy) - dy>0 up.
            # CGEventCreateScrollWheelEvent argument order: source, units, wheelCount, wheel1, ...
            
            wheel_event = Quartz.CGEventCreateScrollWheelEvent(
                None, Quartz.kCGScrollEventUnitPixel, 2, dy * 10, dx * 10
            )
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, wheel_event)
            return True
        except Exception as e:
            logger.error(f"Scroll failed: {e}")
            return False

    def _quartz_key_event(self, key_code_or_str: int | str, modifiers: list[str] = None) -> bool:
        """
        Send a key event using Quartz directly.
        Currently primarily used for Enter/Return to ensure reliability.
        """
        try:
            # Quartz virtual key codes
            # Source: Carbon.framework/Versions/A/Frameworks/HIToolbox.framework/Versions/A/Headers/Events.h
            vk_map = {
                "return": 36,  # kVK_Return
                "enter": 76,   # kVK_ANSI_KeypadEnter
                "tab": 48,
                "space": 49,
                "backspace": 51,
                "delete": 117,
                "escape": 53,
                "left": 123,
                "right": 124,
                "down": 125,
                "up": 126,
            }
            
            vk = None
            if isinstance(key_code_or_str, int):
                vk = key_code_or_str
            elif str(key_code_or_str).lower() in vk_map:
                vk = vk_map[str(key_code_or_str).lower()]
            
            # If not in map, fallback to pyautogui logic via press_key or just fail for now
            if vk is None:
                return False

            # Create event source
            src = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStateHIDSystemState)
            
            # Modifiers
            flags = 0
            if modifiers:
                if "cmd" in modifiers or "command" in modifiers:
                    flags |= Quartz.kCGEventFlagMaskCommand
                if "ctrl" in modifiers or "control" in modifiers:
                    flags |= Quartz.kCGEventFlagMaskControl
                if "alt" in modifiers or "option" in modifiers:
                    flags |= Quartz.kCGEventFlagMaskAlternate
                if "shift" in modifiers:
                    flags |= Quartz.kCGEventFlagMaskShift

            # Key Down
            evt_down = Quartz.CGEventCreateKeyboardEvent(src, vk, True)
            if flags:
                Quartz.CGEventSetFlags(evt_down, flags)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, evt_down)
            
            time.sleep(0.05) # Hold briefly
            
            # Key Up
            evt_up = Quartz.CGEventCreateKeyboardEvent(src, vk, False)
            if flags:
                Quartz.CGEventSetFlags(evt_up, flags)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, evt_up)
            
            return True
        except Exception as e:
            logger.error(f"Quartz key event failed: {e}")
            return False

    def type_text(self, text: str, enter: bool = True) -> bool:
        try:
            # Select all first to ensure we replace text instead of appending
            self.press_key("a", modifiers=["command"])
            time.sleep(0.1)

            # PyAutoGUI typewrite handles string mapping well, keep using it for text
            pyautogui.write(text, interval=0.01)  # Small interval to mimic typing
            
            # Wait for UI to process text
            time.sleep(0.5) 
            
            if enter:
                # Use Quartz for Return key to ensure it triggers
                if not self._quartz_key_event("return"):
                    # Fallback
                    pyautogui.press("enter")
                # Wait for potential navigation/submit
                time.sleep(0.5)
            return True
        except Exception as e:
            logger.error(f"Type text failed: {e}")
            return False

    def press_key(self, key_code: str, modifiers: list[str] = None) -> bool:
        try:
            # Normalize key_code
            key_map = {
                "return": "enter",
                "\n": "enter",
                "escape": "esc",
                "delete": "backspace", # On Mac keyboards, the 'delete' key is backspace
                "del": "delete",       # Forward delete
                "control": "ctrl",
                "ctl": "ctrl",
                "opt": "option",
                "alt": "option",
                "cmd": "command",
                "windows": "command",  # Map Windows key to Command
                "meta": "command",
                "super": "command",
                "arrowup": "up",
                "arrowdown": "down",
                "arrowleft": "left",
                "arrowright": "right",
            }
            
            norm_key = key_code.lower()
            if norm_key in key_map:
                norm_key = key_map[norm_key]
            
            # Normalize modifiers
            norm_mods = []
            if modifiers:
                for mod in modifiers:
                    m = mod.lower()
                    if m in key_map:
                        m = key_map[m]
                    norm_mods.append(m)

            # Execution
            if norm_mods:
                # Try Quartz first for modified keys
                if self._quartz_key_event(norm_key, norm_mods):
                    return True
                    
                # Fallback to PyAutoGUI
                for mod in norm_mods:
                    pyautogui.keyDown(mod)

                pyautogui.press(norm_key)

                # Release modifiers in reverse order
                for mod in reversed(norm_mods):
                    pyautogui.keyUp(mod)
            else:
                # Try Quartz first
                if self._quartz_key_event(norm_key):
                    return True
                    
                pyautogui.press(norm_key)

            return True
        except Exception as e:
            logger.error(f"Press key failed: {e}")
            return False

    def home(self) -> bool:
        # Simulate Desktop switching or minimizing all windows?
        # On macOS, maybe F11 (Show Desktop) or Cmd+H (Hide App)?
        # For now, let's map HOME to "Show Desktop" (Fn+F11 or Cmd+F3 usually)
        # Or just ignore it as desktop concept is different
        logger.info("HOME action triggered - mapping to Show Desktop (Cmd+F3)")
        return self.press_key("f3", modifiers=["command"])

    def back(self) -> bool:
        # Map BACK to Esc or Cmd+[
        return self.press_key("esc")

    # --- DeviceExecutor Protocol Compatibility ---

    def tap(self, x: int, y: int) -> bool:
        return self.click(x, y)

    def double_tap(self, x: int, y: int) -> bool:
        return self.click(x, y, double=True)

    def long_press(self, x: int, y: int, duration_ms: int = 2000) -> bool:
        try:
            lx, ly = self._to_logical_coords(x, y)
            pyautogui.moveTo(lx, ly, duration=0.2)
            pyautogui.mouseDown()
            time.sleep(duration_ms / 1000.0)
            pyautogui.mouseUp()
            return True
        except Exception as e:
            logger.error(f"Long press failed: {e}")
            return False

    def press_back(self) -> bool:
        return self.back()

    def press_home(self) -> bool:
        return self.home()

    def launch_app(self, app_name: str) -> bool:
        """Launch app or bring it to front if already running."""
        try:
            workspace = AppKit.NSWorkspace.sharedWorkspace()
            
            # 1. Try to find by localized name or bundle ID
            target_app = None
            for app in workspace.runningApplications():
                if app.localizedName() == app_name or app.bundleIdentifier() == app_name:
                    target_app = app
                    break
            
            if target_app:
                # Force activation
                success = target_app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
                if success:
                    logger.info(f"Activated running app: {app_name}")
                    # Give it a moment to animate
                    time.sleep(0.5)
                    return True

            # 2. If not running or activation failed, launch it
            success = workspace.launchApplication_(app_name)
            if success:
                logger.info(f"Launched app: {app_name}")
                time.sleep(1.0) # Wait for launch
                return True
                
            return False
        except Exception as e:
            logger.error(f"Launch app failed: {e}")
            return False

    def close_app(self, app_name: str) -> bool:
        """Close app by name or bundle ID."""
        try:
            workspace = AppKit.NSWorkspace.sharedWorkspace()
            target_app = None
            for app in workspace.runningApplications():
                if app.localizedName() == app_name or app.bundleIdentifier() == app_name:
                    target_app = app
                    break

            if target_app:
                target_app.terminate()
                return True
            return False
        except Exception as e:
            logger.error(f"Close app failed: {e}")
            return False

    def list_running_apps(self) -> str:
        """List running applications."""
        try:
            workspace = AppKit.NSWorkspace.sharedWorkspace()
            apps = []
            for app in workspace.runningApplications():
                if app.activationPolicy() == AppKit.NSApplicationActivationPolicyRegular:
                    apps.append(f"{app.localizedName()}")
            return ", ".join(apps)
        except Exception as e:
            logger.error(f"List apps failed: {e}")
            return ""

    def right_click(self, x: int, y: int) -> bool:
        return self.click(x, y, button="right")
