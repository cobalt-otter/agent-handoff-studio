"""Local application and JSON CLI entry point."""
import argparse
import json
import sys

from studio import __version__
from studio.errors import StudioError


def arguments():
    parser = argparse.ArgumentParser(prog="agent-handoff-studio",
                                     description="Local Git artifact reviews. Run without arguments to start the local UI.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")
    serve = sub.add_parser("serve", help="serve the local interface on 127.0.0.1")
    serve.add_argument("--open", action="store_true", help="open a local URL in the default browser")
    serve.add_argument("--port", type=int, default=0, help="default uses a new random port")
    demo = sub.add_parser("demo", help="create two synthetic practice repositories")
    demo.add_argument("--out", required=True, help="new directory outside any Git workspace")
    for key, summary in (("scan", "list Git boundaries and sizes, without hashing payloads"),
                         ("preview", "measure and compare selected files"),
                         ("pack", "review and export selected files to a new folder")):
        command = sub.add_parser(key, help=summary)
        command.add_argument("source", help="Git worktree root")
        command.add_argument("--receiver", default="", help="other Git worktree root, optional")
        if key != "scan":
            command.add_argument("--pick", action="append", required=True, help="exact source-relative path, repeatable")
        if key == "pack":
            command.add_argument("--out", required=True, help="new directory outside any Git workspace")
    verify = sub.add_parser("verify", help="verify a ZIP independently, then compare a receiving checkout")
    verify.add_argument("package")
    verify.add_argument("--receiver", required=True)
    verify.add_argument("--digest", default="", help="expected ZIP SHA-256 from a separate trusted channel")
    verify.add_argument("--out", default="", help="optional new report directory")
    audit = sub.add_parser("audit", help="check a possibly interrupted Studio output directory")
    audit.add_argument("folder")
    bundle = sub.add_parser("bundle", help="check a separate Git bundle's prerequisites and advertised tips")
    bundle.add_argument("root")
    bundle.add_argument("file")
    return parser.parse_args()


def run(args):
    from studio import workflow
    if args.command == "demo":
        from studio.example import create
        return create(args.out), 0
    if args.command == "verify":
        data = workflow.verify(args.package, args.receiver, args.digest, args.out)
        return data, int(data["verdict"] != "MATCH")
    if args.command == "audit":
        from studio.recovery import audit
        data = audit(args.folder)
        return data, int(data["state"] != "COMPLETE")
    if args.command == "bundle":
        from studio.repo import bundle_info
        data = bundle_info(args.root, args.file)
        return data, int(not all(data.values()))
    session = workflow.Studio()
    if args.command == "scan":
        scan = session.scan(args.source, args.receiver)
        return {k: v for k, v in scan.items() if k != "scan_id"}, 0
    reviewed = session.preview_now(args.source, args.receiver, args.pick)
    if args.command == "preview":
        return {k: v for k, v in reviewed.items() if k != "preview_id"}, 0
    return session.pack(reviewed["preview_id"], args.out), 0


def main():
    args = arguments()
    try:
        from studio.sandbox import require_platform
        require_platform()
        if not args.command or args.command == "serve":
            from studio.server import serve
            serve(getattr(args, "port", 0), getattr(args, "open", False))
            return 0
        data, status = run(args)
        print(json.dumps(data, ensure_ascii=True, indent=2))
        return status
    except StudioError as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, ValueError, RuntimeError, OverflowError):
        print("Check local paths, Git, permissions and free space. Use a new output folder.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
