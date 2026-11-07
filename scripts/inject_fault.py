"""Arm, list or clear worker faults.

    python -m scripts.inject_fault arm --point after_commit --mode kill_worker --count 1
    python -m scripts.inject_fault arm --point before_predict --mode delay --delay-ms 500 --count -1
    python -m scripts.inject_fault arm --point before_commit --mode exit_process --worker worker-1
    python -m scripts.inject_fault list
    python -m scripts.inject_fault clear [--point before_commit]

Points: before_predict, before_commit, after_commit
Modes:  kill_worker, exit_process, raise_error, delay
"""

import argparse
import json

from workers import faults


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Arm, list or clear worker faults.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    arm = sub.add_parser("arm")
    arm.add_argument("--point", required=True, choices=faults.POINTS)
    arm.add_argument("--mode", required=True, choices=faults.MODES)
    arm.add_argument("--count", type=int, default=1, help="times to fire; -1 = unlimited")
    arm.add_argument("--worker", help="only fire on this worker (e.g. worker-1)")
    arm.add_argument("--delay-ms", type=int, default=0)

    sub.add_parser("list")

    clear = sub.add_parser("clear")
    clear.add_argument("--point", choices=faults.POINTS)

    args = parser.parse_args()
    if args.command == "arm":
        spec = faults.arm(args.point, args.mode, args.count, args.worker, args.delay_ms)
        print(json.dumps({"armed": spec}, indent=2))
    elif args.command == "clear":
        faults.clear(args.point)
        print(json.dumps({"cleared": args.point or "all"}))
    else:
        print(json.dumps(faults.status(), indent=2))


if __name__ == "__main__":
    main()
