#!/usr/bin/env python3
"""Platurum (BR-135): the background check of an agent of tests/regtest/regtest.sh, run while its daemon is stopped —
what the Android job runs (electrum/channel_watch.py run). No wallet is opened.

usage: channel_watch_check.py run <electrum dir>          runs the check, prints its outcome as JSON on the last line
       channel_watch_check.py has <electrum dir> <txid>   exit 0 if the store has penalties for that old state
"""
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from electrum import constants, util  # noqa: E402
from electrum.simple_config import SimpleConfig  # noqa: E402


def main():
    cmd, electrum_dir = sys.argv[1], sys.argv[2]
    constants.BitcoinRegtest.set_as_network()
    config = SimpleConfig({'regtest': True, 'electrum_path': electrum_dir, 'verbosity': '*',
                           # BR-694: the check runs only once the person chose the server (as the app does); the
                           # agents of the regtest have one set without this answer. The value is the default
                           SimpleConfig.NETWORK_AUTO_CONNECT.key(): True,
                           SimpleConfig.CONFIG_FORGET_CHANGES.key(): True})
    from electrum import channel_watch
    if cmd == 'has':
        path = channel_watch.store_path(config)
        if not os.path.exists(path):
            sys.exit(1)
        conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
        try:
            row = conn.execute("SELECT 1 FROM penalties WHERE hint=?",
                               (channel_watch.hint_for_txid(sys.argv[3]),)).fetchone()
        except sqlite3.Error:
            row = None
        finally:
            conn.close()
        sys.exit(0 if row else 1)
    if cmd == 'run':
        from electrum.logging import configure_logging
        configure_logging(config, log_to_file=False)
        loop, stop_loop, loop_thread = util.create_and_start_event_loop()
        try:
            entry = channel_watch.run(config)
        finally:
            loop.call_soon_threadsafe(stop_loop.set_result, 1)
            loop_thread.join(timeout=10)
        print(json.dumps(entry, sort_keys=True))
        sys.stdout.flush()
        os._exit(0)
    sys.exit(f"unknown command {cmd}")


if __name__ == '__main__':
    main()
