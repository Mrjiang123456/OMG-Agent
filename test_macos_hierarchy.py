
import sys
import logging

# Set up logging
logging.basicConfig(level=logging.INFO)

# Mock dependencies if missing
try:
    import ApplicationServices
    print("ApplicationServices imported successfully")
except ImportError:
    print("ApplicationServices not found")

from omg_agent.core.agent.device.macos.executor import MacOSDevice

def test_hierarchy_dump():
    print("\n--- Testing UI Hierarchy Dump ---")
    try:
        device = MacOSDevice()
        dump = device.dump_hierarchy()
        print(f"Dump result length: {len(dump)}")
        print("First 500 chars of dump:")
        print(dump[:500])
        
        if "Error" in dump and "ApplicationServices" in dump:
             print("TEST FAILED: ApplicationServices missing")
        elif not dump:
             print("TEST WARNING: Empty dump (maybe permissions?)")
        else:
             print("TEST PASSED: Hierarchy dumped")
             
    except Exception as e:
        print(f"TEST FAILED: {e}")

if __name__ == "__main__":
    test_hierarchy_dump()
