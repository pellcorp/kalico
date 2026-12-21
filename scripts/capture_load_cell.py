#!/usr/bin/env python3
# Capture load cell samples through Klipper's existing API socket.
#
# This file may be distributed under the terms of the GNU GPLv3 license.

"""Record load_cell/dump_force to CSV and timestamped API messages to JSONL.

Run on the Klipper host, using the socket path from Klippy's -a option:
    python3 scripts/capture_load_cell.py /path/to/klippy.sock /tmp/z-home

Wait for "Recording", home Z from the printer UI, then press Ctrl+C after
the failure. No motion commands are sent. The force stream does not include
the MCU's filtered force or an exact trigger marker.
"""

import argparse
import csv
import json
import math
import socket
import sys
import time
from contextlib import ExitStack
from pathlib import Path


def positive_seconds(value):
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("duration must be positive and finite")
    return seconds


def record(sock, csv_file, message_file, load_cell, duration):
    request = {
        "id": 1,
        "method": "load_cell/dump_force",
        "params": {
            "load_cell": load_cell,
            "response_template": {"stream": "load_cell"},
        },
    }
    sock.sendall(json.dumps(request).encode() + b"\x03")
    sock.settimeout(0.5)
    writer = csv.writer(csv_file)
    header = None
    sample_count = errors = overflows = 0
    pending = b""
    deadline = None if duration is None else time.monotonic() + duration
    print("Waiting for load cell subscription...", file=sys.stderr)
    try:
        while deadline is None or time.monotonic() < deadline:
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                raise ConnectionError("Klipper closed its API socket")
            pending += chunk
            while b"\x03" in pending:
                frame, pending = pending.split(b"\x03", 1)
                if not frame:
                    continue
                message = json.loads(frame)
                message_file.write(
                    json.dumps({"received_at": time.time(), "message": message})
                    + "\n"
                )
                message_file.flush()
                if "error" in message:
                    raise RuntimeError(
                        "Klipper API error: %s" % message["error"]
                    )
                if message.get("id") == 1:
                    header = message.get("result", {}).get("header")
                    if not header:
                        raise RuntimeError(
                            "Subscription returned no sample header"
                        )
                    writer.writerow(header)
                    csv_file.flush()
                    print(
                        "Recording %s. Run homing from your printer UI; "
                        "press Ctrl+C after the failure." % load_cell,
                        file=sys.stderr,
                    )
                elif message.get("stream") == "load_cell":
                    if header is None:
                        raise RuntimeError(
                            "Samples arrived before their header"
                        )
                    batch = message["params"]
                    batch_errors = batch.get("errors", 0)
                    batch_overflows = batch.get("overflows", 0)
                    errors += batch_errors
                    overflows += batch_overflows
                    if batch_errors or batch_overflows:
                        print(
                            "Sensor batch: %s errors, %s overflows"
                            % (batch_errors, batch_overflows),
                            file=sys.stderr,
                        )
                    for row in batch.get("data", []):
                        if len(row) != len(header):
                            raise RuntimeError(
                                "Sample width differs from header"
                            )
                        writer.writerow(row)
                        sample_count += 1
                    csv_file.flush()
        if header is None:
            raise RuntimeError(
                "Capture ended before subscription was confirmed"
            )
    except KeyboardInterrupt:
        pass
    finally:
        print(
            "Captured %s samples; sensor reports: %s errors, %s overflows."
            % (sample_count, errors, overflows),
            file=sys.stderr,
        )


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "socket", help="Klipper API Unix socket (Klippy -a path)"
    )
    parser.add_argument(
        "output_prefix", help="create PREFIX.csv and PREFIX.jsonl"
    )
    parser.add_argument("--load-cell", default="load_cell_probe")
    parser.add_argument(
        "--duration",
        type=positive_seconds,
        help="stop after this many seconds; otherwise record until Ctrl+C",
    )
    args = parser.parse_args()
    csv_path = Path(args.output_prefix + ".csv")
    message_path = Path(args.output_prefix + ".jsonl")
    try:
        # Check both paths before opening either file; never overwrite a capture.
        for path in (csv_path, message_path):
            if path.exists():
                raise FileExistsError("Capture already exists: %s" % path)
        with ExitStack() as stack:
            sock = stack.enter_context(socket.socket(socket.AF_UNIX))
            sock.settimeout(5.0)
            sock.connect(args.socket)
            csv_file = stack.enter_context(csv_path.open("x", newline=""))
            message_file = stack.enter_context(message_path.open("x"))
            print(
                "Saving %s and %s" % (csv_path, message_path), file=sys.stderr
            )
            record(sock, csv_file, message_file, args.load_cell, args.duration)
    except (OSError, ValueError, RuntimeError) as exc:
        print("Capture failed: %s" % exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
