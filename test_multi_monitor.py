import pyautogui
import time
import Quartz

def test_coords():
    print("Current position:", pyautogui.position())
    
    # Try to move to a known negative coordinate if possible
    # We can get display list to see if we have negative origins
    (err, active_displays, count) = Quartz.CGGetActiveDisplayList(10, None, None)
    for i in range(count):
        disp_id = active_displays[i]
        bounds = Quartz.CGDisplayBounds(disp_id)
        print(f"Display {i}: ID={disp_id}, Origin=({bounds.origin.x}, {bounds.origin.y}), Size=({bounds.size.width}, {bounds.size.height})")
        
        target_x = int(bounds.origin.x + bounds.size.width / 2)
        target_y = int(bounds.origin.y + bounds.size.height / 2)
        
        print(f"Moving to Display {i} center: ({target_x}, {target_y})")
        pyautogui.moveTo(target_x, target_y, duration=1)
        time.sleep(0.5)
        print("New position:", pyautogui.position())

if __name__ == "__main__":
    test_coords()
