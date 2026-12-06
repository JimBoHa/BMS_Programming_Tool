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
    from .native_caf_workflow import convert, local_arguments, local_inputs, save_new

    native = sub.add_parser(
        "native-to-caf", help="Open a native application as an editable local CAF"
    )
    local_arguments(native)
    build = sub.add_parser(
        "caf-to-native", help="Review CAF edits against their original native application"
    )
    local_arguments(build, require_output=False)
    build.add_argument("--edited", type=Path, required=True)
    build.add_argument("--review-sha256")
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
    args = parser.parse_args()
    if args.command == "serve":
        import uvicorn

        from .app import create_app

        if args.open_browser:
            import threading
            import webbrowser

            threading.Timer(1.5, lambda: webbrowser.open(f"http://127.0.0.1:{args.port}")).start()
        uvicorn.run(create_app(args.data), host="127.0.0.1", port=args.port, access_log=False)
    elif args.command == "caf-to-native":
        from .application_store import read_private
        from .caf import MAX_ARCHIVE
        from .native_caf_compile import compile_copy

        try:
            if bool(args.output) != bool(args.review_sha256):
                raise ValueError(
                    "To save the native copy, supply both --output and --review-sha256."
                )
            result, report = compile_copy(
                **local_inputs(args), edited=read_private(args.edited, MAX_ARCHIVE)
            )
            if args.output:
                if report["review_sha256"] != args.review_sha256:
                    raise ValueError(
                        "Native source, edited CAF or proposal changed. Review the files again."
                    )
                save_new(args.output, result)
        except (ValueError, OSError) as exc:
            parser.exit(1, f"{exc}\n")
        print(json.dumps(report, indent=2))
    elif args.command == "native-to-caf":
        try:
            result, report = convert(**local_inputs(args))
            save_new(args.output, result)
        except (ValueError, OSError) as exc:
            parser.exit(1, f"{exc}\n")
        print(json.dumps(report, indent=2))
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
