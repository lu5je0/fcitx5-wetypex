"""Prepare the Nix runtime with the same archive and slice checks as user setup."""

import argparse
from pathlib import Path

from runtime_manager import RuntimeManager, atomic_json
from setup_runtime import UI_REQUIRED, install_ui_resources, install_voice_resources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("architecture", choices=("x86_64", "arm64"))
    args = parser.parse_args()

    work = args.output / "runtime"
    manager = RuntimeManager(args.output, work, None, install_ui_resources,
                             install_voice_resources, UI_REQUIRED)
    manager.arch = args.architecture
    work.mkdir(parents=True)
    atomic_json(work / "runtime.json", manager.prepare_runtime(work, manager.profile()))


if __name__ == "__main__":
    main()
