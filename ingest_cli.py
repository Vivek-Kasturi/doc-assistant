#!/usr/bin/env python3
"""
CLI helper to run ingestion without starting the web server.

Usage:
  python ingest_cli.py --local              # ingest data/ directory
  python ingest_cli.py --local --dir /path  # ingest custom directory
  python ingest_cli.py --drive              # ingest Google Drive root
  python ingest_cli.py --drive --folder-id FOLDER_ID
"""

import argparse
import sys

sys.path.insert(0, ".")  # run from project root


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest documents into ChromaDB")
    parser.add_argument("--local", action="store_true", help="Ingest from local directory")
    parser.add_argument("--drive", action="store_true", help="Ingest from Google Drive")
    parser.add_argument("--dir", default=None, help="Override local directory (default: data/)")
    parser.add_argument("--folder-id", default=None, help="Google Drive folder ID")
    args = parser.parse_args()

    if args.local:
        from app.rag.ingest import ingest_directory
        from app.core.config import DATA_DIR

        target = args.dir or DATA_DIR
        print(f"Ingesting from: {target}")
        result = ingest_directory(target)
        _print_result(result)

    elif args.drive:
        from app.utils.drive import ingest_from_drive

        print("Ingesting from Google Drive…")
        result = ingest_from_drive(args.folder_id)
        _print_result(result)

    else:
        parser.print_help()
        sys.exit(1)


def _print_result(result: dict) -> None:
    print(f"Files processed : {result['files']}")
    print(f"Chunks stored   : {result['chunks']}")
    if result.get("processed"):
        print("  Processed:", ", ".join(result["processed"]))
    if result.get("errors"):
        print("  Errors:")
        for e in result["errors"]:
            print(f"    {e}")


if __name__ == "__main__":
    main()
