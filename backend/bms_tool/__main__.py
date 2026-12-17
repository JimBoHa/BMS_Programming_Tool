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
    native.add_argument(
        "--cv",
        action="store_true",
        help="Read a CVM03050 base application with its release catalog",
    )
    cv = sub.add_parser("compile-cv", help="Review or save a local CVM03050 engineering image")
    for name in ("caf", "release", "catalog", "reference", "output"):
        cv.add_argument("--" + name, type=Path, required=name in ("caf", "release", "catalog"))
    cv.add_argument("--review-sha256")
    cv.add_argument(
        "--inspection", type=Path, help="Assign a local template from a routed CV inspection"
    )
    compare = sub.add_parser("compare-cv", help="Check a second CVM image or editor round trip")
    for name in ("expected", "release", "catalog"):
        compare.add_argument("--" + name, type=Path, required=True)
    observed = compare.add_mutually_exclusive_group(required=True)
    observed.add_argument("--observed", type=Path, help="Second local native application image")
    observed.add_argument("--resaved-caf", type=Path, help="Local CAF saved by an editor")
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
    elif args.command == "compare-cv":
        from .application_store import read_private
        from .caf import MAX_ARCHIVE
        from .moi_application import MAX_SOURCE
        from .native_caf_schema import MAX_CATALOG, MAX_RELEASE
        from .native_cv_compare import compare_cv

        try:
            report = compare_cv(
                read_private(args.expected, MAX_SOURCE),
                read_private(args.release, MAX_RELEASE),
                read_private(args.catalog, MAX_CATALOG),
                observed=read_private(args.observed, MAX_SOURCE) if args.observed else None,
                resaved_caf=read_private(args.resaved_caf, MAX_ARCHIVE)
                if args.resaved_caf
                else None,
            )
        except (ValueError, OSError) as exc:
            parser.exit(1, f"{exc}\n")
        print(json.dumps(report, indent=2))
        if not report["match_except_compression_and_property_order"]:
            parser.exit(1)
    elif args.command == "compile-cv":
        from .application_store import read_private
        from .caf import MAX_ARCHIVE
        from .moi_application import MAX_SOURCE
        from .native_caf_schema import MAX_CATALOG, MAX_RELEASE
        from .native_cv_compile import compile_cv

        try:
            if bool(args.output) != bool(args.review_sha256):
                raise ValueError("Saving requires both --output and --review-sha256.")
            inspection = None
            if args.inspection:
                inspection = json.loads(read_private(args.inspection, 16384))
                if not isinstance(inspection, dict):
                    raise ValueError("Expected a CV inspection document.")
            result, report = compile_cv(
                read_private(args.caf, MAX_ARCHIVE),
                read_private(args.release, MAX_RELEASE),
                read_private(args.catalog, MAX_CATALOG),
                reference=read_private(args.reference, MAX_SOURCE) if args.reference else None,
                inspection=inspection,
            )
            if args.output:
                if report["review_sha256"] != args.review_sha256:
                    raise ValueError("Review changed. Review the current CV sources again.")
                save_new(args.output, result)
        except (ValueError, OSError) as exc:
            parser.exit(1, f"{exc}\n")
        print(json.dumps(report, indent=2))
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
            if args.cv:
                from .native_caf_export import export_caf

                if args.static or args.dynamic:
                    raise ValueError(
                        "CV export reads only the base application. Preserve both saved files separately."
                    )
                result, report = export_caf(**local_inputs(args), cv=True)
                report["saved_parameters_included"] = False
            else:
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
