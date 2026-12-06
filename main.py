"""Line-based database CLI, usable interactively or through a pipe."""

import sys

from database import Database


def run(database: Database) -> None:
    for line in sys.stdin:
        parts = line.strip().split(maxsplit=2)
        if not parts:
            continue
        command = parts[0].upper()
        if command != "SET":
            parts = line.split()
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
            print("" if value is None else value, flush=True)
        elif command in ("DEL", "EXISTS"):
            if len(parts) != 2:
                print(f"ERROR: usage: {command} <key>", flush=True)
                continue
            result = database.delete(parts[1]) if command == "DEL" else database.exists(parts[1])
            print(int(result), flush=True)
        elif command == "MSET":
            if len(parts) < 3 or len(parts) % 2 != 1:
                print("ERROR: usage: MSET <key> <value> ...", flush=True)
                continue
            database.mset(list(zip(parts[1::2], parts[2::2])))
            print("OK", flush=True)
        elif command == "MGET":
            if len(parts) < 2:
                print("ERROR: usage: MGET <key> ...", flush=True)
                continue
            for value in database.mget(parts[1:]):
                print("" if value is None else value, flush=True)
        elif command == "RANGE":
            if len(parts) != 3:
                print('ERROR: usage: RANGE <start> <end>', flush=True)
                continue
            start, end = ("" if bound == '""' else bound for bound in parts[1:])
            for key in database.range_keys(start, end):
                print(key, flush=True)
            print("END", flush=True)
        elif command == "EXPIRE":
            if len(parts) != 3:
                print("ERROR: usage: EXPIRE <key> <seconds>", flush=True)
                continue
            try:
                seconds = int(parts[2])
                # Reject integers too large to represent as an absolute timestamp.
                float(seconds)
            except (ValueError, OverflowError):
                print("ERROR: expiration must be an integer in range", flush=True)
                continue
            print(int(database.expire(parts[1], seconds)), flush=True)
        elif command == "TTL":
            if len(parts) != 2:
                print("ERROR: usage: TTL <key>", flush=True)
                continue
            print(database.ttl(parts[1]), flush=True)
        elif command in ("BEGIN", "COMMIT", "ABORT"):
            if len(parts) != 1:
                print(f"ERROR: usage: {command}", flush=True)
                continue
            try:
                if command == "BEGIN":
                    database.begin()
                elif command == "COMMIT":
                    database.commit()
                else:
                    database.abort()
            except ValueError as error:
                print(f"ERROR: {error}", flush=True)
                continue
            print("OK", flush=True)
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
