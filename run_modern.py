#!/usr/bin/env python
"""
OMG-Agent Modern GUI launcher

Usage:
    python run_modern.py [--mode {android,macos}]
"""
import argparse
import platform

if __name__ == "__main__":
    from omg_agent.gui import run_gui

    # Auto-detect default mode
    default_mode = "macos" if platform.system() == "Darwin" else "android"

    parser = argparse.ArgumentParser(description="OMG-Agent Modern GUI")
    parser.add_argument(
        "--mode", default=default_mode, choices=["android", "macos"], help="Operation mode"
    )
    args = parser.parse_args()

    run_gui(mode=args.mode)
