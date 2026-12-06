"""Line-based database CLI, usable interactively or through a pipe."""

import sys

from database import Database


def run(database: Database) -> None:
    for line in sys.stdin:
        parts = line.strip().split(maxsplit=2)
        if not parts:
            continue
        command = parts[0].upper()
        if command == "SET":
            if len(parts) != 3:
                print("ERROR: usage: SET <key> <value>", flush=True)
                continue
            database.set(parts[1], parts[2])
            print("OK", flush=True)
        elif command == "GET":
            if len(parts) != 2:
                print("ERROR: usage: GET <key>", flush=True)
                continue
            value = database.get(parts[1])
            print("NULL" if value is None else value, flush=True)
        elif command == "EXIT":
            if len(parts) != 1:
                print("ERROR: usage: EXIT", flush=True)
                continue
            return
        else:
            print("ERROR: unknown command", flush=True)


def main() -> int:
    try:
        run(Database())
    except (OSError, ValueError) as error:
        # Stop after a storage failure: an interrupted append may need repair.
        print(f"ERROR: {error}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
