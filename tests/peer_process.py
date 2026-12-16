"""
Helper for TestTwoProcesses: a headless echo peer running in its own process.

Usage: python tests/peer_process.py <port>
Prints LISTENING once ready, echoes every chat message back, exits on "/quit".
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.peer_manager import EventKind, PeerManager  # noqa: E402


def main() -> int:
    port = int(sys.argv[1])
    manager = PeerManager("ChildProcess")
    manager.start_server("127.0.0.1", port)
    print("LISTENING", flush=True)
    try:
        while True:
            ev = manager.events.get(timeout=30)
            if ev.kind == EventKind.MESSAGE_RECEIVED:
                text = ev.data["record"].text
                if text == "/quit":
                    return 0
                manager.send_chat(f"echo: {text}")
    finally:
        manager.shutdown()


if __name__ == "__main__":
    sys.exit(main())
