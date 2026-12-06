"""Platurum (BR-458): the emulator harness's runner. Stdlib only (the emulator image has python3 3.12 and no PIL, V4).

Host side: `python3 -I -m emutest prepare|verdict …` (faults checked on REF's sources before any emulator starts, the
APK's records, the verdict printed). Inside the emulator container: `python3 -I -m emutest run …` (adb local, the stand's
RPC on the shared namespace's 127.0.0.1). See contrib/platurum/emulator/README.md.
"""
