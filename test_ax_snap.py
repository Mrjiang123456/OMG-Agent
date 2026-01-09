
import ApplicationServices
import Quartz
import time
import pyautogui

def test_element_at_mouse():
    print("Move your mouse over various UI elements (buttons, icons)...")
    print("Press Ctrl+C to stop.")
    
    try:
        while True:
            # Get current mouse position (Logical)
            loc = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
            x, y = loc.x, loc.y
            
            print(f"\n--- Checking at ({x:.1f}, {y:.1f}) ---")
            
            # Create System Wide Element
            system_wide = ApplicationServices.AXUIElementCreateSystemWide()
            
            # Hit test
            # Note: coordinates for AX are in screen coordinates (logical)
            err, element = ApplicationServices.AXUIElementCopyElementAtPosition(
                system_wide, x, y, None
            )
            
            if err == 0 and element:
                # Get Role
                _, role = ApplicationServices.AXUIElementCopyAttributeValue(
                    element, ApplicationServices.kAXRoleAttribute, None
                )
                
                # Get Title
                _, title = ApplicationServices.AXUIElementCopyAttributeValue(
                    element, ApplicationServices.kAXTitleAttribute, None
                )
                
                # Get Position & Size to calculate center
                _, pos_val = ApplicationServices.AXUIElementCopyAttributeValue(
                    element, ApplicationServices.kAXPositionAttribute, None
                )
                _, size_val = ApplicationServices.AXUIElementCopyAttributeValue(
                    element, ApplicationServices.kAXSizeAttribute, None
                )
                
                if pos_val and size_val:
                    # Manually parsing AXValue is hard in PyObjC without a helper, 
                    # but let's try to see what we get.
                    # Usually returned as AXValueRef, need to unpack.
                    
                    # For quick debug, we might see the raw object description
                    print(f"Element Found: Role={role}, Title='{title}'")
                    print(f"Raw Pos: {pos_val}")
                    print(f"Raw Size: {size_val}")
                    
                    # In a real implementation, we need to unpack AXValue
                    # But just knowing we found *something* is a good start.
            else:
                print("No element found at this position.")
                
            time.sleep(1)
            
    except KeyboardInterrupt:
        print("\nStopped.")

if __name__ == "__main__":
    test_element_at_mouse()
