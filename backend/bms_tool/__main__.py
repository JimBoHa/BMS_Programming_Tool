"""CLI for the local studio and reproducible offline batch work."""

import argparse
import json
from pathlib import Path

from .caf import CafArchive
from .engine import run_scenario, validate
from .formats import export_program, import_program


def main():
    parser = argparse.ArgumentParser(
        description="BMS Studio local editor, simulator, and interoperability tools"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--data")
    serve.add_argument("--open-browser", action="store_true")
    for name in ("validate", "simulate", "export", "caf"):
        p = sub.add_parser(name)
        p.add_argument("file", type=Path)
        if name == "simulate":
            p.add_argument("--scenario", type=Path, required=True)
        if name == "export":
            p.add_argument(
                "--format",
                choices=[
                    "json",
                    "st",
                    "plcopen",
                    "graphml",
                    "sedona",
                    "sedona-sax",
                    "sedona-sab",
                    "bog",
                    "temco-bas",
                ],
                required=True,
            )
            p.add_argument("--output", type=Path, required=True)
    firmware = sub.add_parser("firmware-review", help="Inspect native backups offline")
    firmware.add_argument("file", type=Path)
    mode = firmware.add_mutually_exclusive_group()
    mode.add_argument("--after", type=Path, help="Later backup of the same target")
    mode.add_argument("--image", action="store_true", help="Inspect a File3 image without a backup")
    upgrade = sub.add_parser(
        "firmware-compare", help="Audit a firmware upgrade using two local backups"
    )
    upgrade.add_argument("before", type=Path)
    upgrade.add_argument("after", type=Path)
    upgrade.add_argument("--expected-firmware", required=True)
    package = sub.add_parser(
        "firmware-package", help="Identify package metadata without installing it"
    )
    package.add_argument("file", type=Path)
    package.add_argument(
        "--caf", type=Path, help="Check a proposed reload against the backup and package"
    )
    package.add_argument("--expected-sha256", help="Independent package digest")
    package.add_argument(
        "--backup", type=Path, help="Compare with a native backup (requires --expected-sha256)"
    )
    args = parser.parse_args()
    if args.command == "serve":
        import uvicorn

        from .app import create_app

        if args.open_browser:
            import threading
            import webbrowser

            threading.Timer(1.5, lambda: webbrowser.open(f"http://127.0.0.1:{args.port}")).start()
        uvicorn.run(create_app(args.data), host="127.0.0.1", port=args.port, access_log=False)
    elif args.command == "firmware-package":
        from .firmware_package import inspect_package

        try:
            result = inspect_package(
                args.file, expected_sha256=args.expected_sha256, backup=args.backup, caf=args.caf
            )
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(json.dumps(result, indent=2))
        if args.caf and result["upgrade_review"]["reload_caf"]["review_required"]:
            raise SystemExit(1)
    elif args.command == "firmware-compare":
        from .firmware_transition import review_transition

        try:
            result = review_transition(args.before, args.after, args.expected_firmware)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(json.dumps(result, indent=2))
        if result["review_required"]:
            raise SystemExit(1)
    elif args.command == "firmware-review":
        from .native_firmware_review import review_paths

        try:
            result = review_paths(args.file, after=args.after, image=args.image)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(json.dumps(result, indent=2))
        if result.get("comparison", {}).get("settings_match") is False:
            raise SystemExit(1)
    elif args.command == "caf":
        print(json.dumps(CafArchive(args.file.read_bytes()).summary(), indent=2))
    else:
        program = import_program(args.file.read_bytes(), args.file.name)
        if args.command == "validate":
            issues = validate(program)
            print(json.dumps([i.model_dump() for i in issues], indent=2))
            if any(i.level == "error" for i in issues):
                raise SystemExit(1)
        elif args.command == "export":
            args.output.write_bytes(export_program(program, args.format)[0])
        elif args.command == "simulate":
            scenario = json.loads(args.scenario.read_text())
            print(json.dumps(run_scenario(program, **scenario), indent=2))


if __name__ == "__main__":
    main()
