"""
Run OMG-Agent in macOS Desktop mode.

Usage:
    python run_macos.py "Open Safari and search for 'hello world'"
    python run_macos.py --gui  # Launch GUI
"""

import sys
import logging
import argparse
from typing import Optional

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

from omg_agent.core.agent import PhoneAgent, AgentConfig, LLMConfig
from omg_agent.core.agent.device.macos.executor import MacOSDevice
from omg_agent.core.agent.device.screenshot import ImagePreprocessConfig


def run(task: str, model: str = "gpt-4o"):
    print(f"🚀 Starting macOS Agent...")
    print(f"📝 Task: {task}")
    print(f"🤖 Model: {model}")
    
    # Initialize Device
    try:
        device = MacOSDevice()
        screen_width, screen_height = device.get_screen_size()
        print(f"🖥️  Connected to macOS: {screen_width}x{screen_height}")
    except Exception as e:
        print(f"❌ Failed to initialize macOS device: {e}")
        print("Please ensure you have permissions (Screen Recording, Accessibility).")
        return

    # Setup configs
    llm_config = LLMConfig(
        model=model,
        api_base=None, # Use env var
        api_key=None   # Use env var
    )
    
    # Use normalized coordinates (0-1000) for better model performance
    agent_config = AgentConfig(
        device_id="local",
        prompt_protocol="macos", # Triggers macOS system prompt
        step_delay=2.0,
        max_steps=20,
        coordinate_max=1000, # Use normalized coordinates
        image_preprocess=ImagePreprocessConfig(
            is_resize=False, # MacOSDevice now returns Logical Resolution (e.g. 1512x982), which is good enough
            target_size=None,
            format="png",
            quality=100
        )
    )
    
    # Initialize Agent with injected device executor
    agent = PhoneAgent(
        llm_config=llm_config, 
        agent_config=agent_config,
        executor=device, # Dependency Injection
        log_callback=print # Simple logging to stdout
    )
    
    # Run
    try:
        result = agent.run(task)
        
        print(f"\n✅ Finished!" if result.success else f"\n❌ Failed")
        print(f"Reason: {result.stop_reason}")
        print(f"Message: {result.message}")
    except KeyboardInterrupt:
        print("\n⚠️ Interrupted by user")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run macOS Agent")
    parser.add_argument("task", nargs="?", help="Task description")
    parser.add_argument("--model", default="gpt-4o", help="Model name")
    parser.add_argument("--gui", action="store_true", help="Launch GUI")
    
    args = parser.parse_args()
    
    if args.gui or not args.task:
        try:
            from omg_agent.gui.modern_window import run_gui
            print("🚀 Launching GUI...")
            run_gui(mode="macos")
        except ImportError as e:
            print(f"❌ Failed to launch GUI: {e}")
            print("Ensure PyQt6 is installed: pip install PyQt6")
    else:
        run(args.task, args.model)
