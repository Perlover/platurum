# Platurum

Platurum is a non-custodial Bitcoin and Lightning wallet for Android, based on
[Electrum](https://github.com/spesmilo/electrum). Your keys stay on your phone.

- Website: <https://platurum.app>
- Google Play: <https://play.google.com/store/apps/details?id=app.platurum.wallet>
- APK with its checksum and certificate: <https://platurum.app/advanced/download/>
- License: MIT (see [LICENCE](LICENCE)); Electrum's copyright notice is kept.
- Publisher and developer: Perlover Traffic s.r.o.

Platurum is a separate app built on Electrum's open-source code. The Electrum developers are
not involved in it and do not endorse it.

## Screenshots

<table>
  <tr>
    <td align="center"><img src="contrib/platurum/screenshots/home.png" width="200" alt="The home screen: the balance, on-chain and Lightning"><br>Balance: on-chain and Lightning</td>
    <td align="center"><img src="contrib/platurum/screenshots/paid.png" width="200" alt="A Lightning invoice just paid"><br>A Lightning payment, paid</td>
  </tr>
  <tr>
    <td align="center"><img src="contrib/platurum/screenshots/history.png" width="200" alt="The history, dark theme"><br>History (dark theme)</td>
    <td align="center"><img src="contrib/platurum/screenshots/explain.png" width="200" alt="What the Lightning figure means"><br>What a figure means (ⓘ)</td>
  </tr>
</table>

## What is different from Electrum

- A new Android interface (Material 3, light and dark), in 35 languages — `electrum/gui/qml/`.
- Lightning routing: the wallet finds routes itself, without trampoline.
- Channel backups to a place you choose (a file, a synced folder, Google Drive in the Play build),
  including each channel's latest state, so that you can close a channel yourself if the other
  node does not respond.

The full list, in plain words: <https://platurum.app/advanced/differences/>.

## On a computer: where the data is

Started on a computer, Platurum keeps its settings and wallets in `~/.platurum` (on Windows: `Platurum` in the
application data), apart from those of an Electrum installed beside it. The directory used before, that of Electrum,
opens with `-D`: `./run_electrum -D ~/.electrum`.

## Building

The Android app is built with Electrum's Docker-based Android build (`contrib/android/`, see
[its README](contrib/android/Readme.md)). Platurum's own scripts wrap it:

- `contrib/platurum/build-test-apk.sh ARCH` — a test APK (debug key, its own package name);
- `contrib/platurum/build-release-apk.sh ARCH [--aab] [--variant play|libre]` — an unsigned
  release APK or the Google Play bundle; `libre` has no Google code;
- `contrib/platurum/release/` — signing and release tooling (see its README).

Release tags are `vX.Y.Z` (for example `v1.0.3`). How to check a downloaded APK:
<https://platurum.app/advanced/download/>.

## Reporting a problem

Bugs and questions: [GitHub issues](https://github.com/Perlover/platurum/issues).
A security problem: please report it privately through this repository's
**Security → Report a vulnerability**.

---

*The rest of this file is Electrum's original README.*

# Electrum - Lightweight Bitcoin client

```
Licence: MIT Licence
Author: Thomas Voegtlin
Language: Python (>= 3.11)
Homepage: https://electrum.org/
```

[![Build Status](https://github.com/spesmilo/electrum/actions/workflows/builds.yml/badge.svg?branch=master)](https://github.com/spesmilo/electrum/actions/workflows/builds.yml)
[![Test coverage statistics](https://coveralls.io/repos/github/spesmilo/electrum/badge.svg?branch=master)](https://coveralls.io/github/spesmilo/electrum?branch=master)
[![Help translate Electrum online](https://d322cqt584bo4o.cloudfront.net/electrum/localized.svg)](https://crowdin.com/project/electrum)


## Getting started

_(If you've come here looking to simply run Electrum,
[you may download it here](https://electrum.org/#download).)_

Electrum itself is pure Python, and so are most of the required dependencies,
but not everything. The following sections describe how to run from source, but here
is a TL;DR:

```
$ sudo apt-get install libsecp256k1-dev
$ ELECTRUM_ECC_DONT_COMPILE=1 python3 -m pip install --user ".[gui,crypto]"
```

### Not pure-python dependencies

#### Qt GUI

If you want to use the Qt interface, install the Qt dependencies:
```
$ sudo apt-get install python3-pyqt6
```

#### QR code scanning

QR code recognition uses QtMultimedia and [zxing-cpp](https://github.com/zxing-cpp/zxing-cpp/):
```
$ sudo apt-get install python3-pyqt6.qtmultimedia libzxing3  # (or libzxing4)
```

#### libsecp256k1

For elliptic curve operations,
[libsecp256k1](https://github.com/bitcoin-core/secp256k1)
is a required dependency.

If you "pip install" Electrum, by default libsecp will get compiled locally,
as part of the `electrum-ecc` dependency. This can be opted-out of,
by setting the `ELECTRUM_ECC_DONT_COMPILE=1` environment variable.
For the compilation to work, besides a C compiler, you need at least:
```
$ sudo apt-get install automake libtool
```
If you opt out of the compilation, you need to provide libsecp in another way, e.g.:
```
$ sudo apt-get install libsecp256k1-dev
```

#### cryptography

Due to the need for fast symmetric ciphers,
[cryptography](https://github.com/pyca/cryptography) is required.
Install from your package manager (or from pip):
```
$ sudo apt-get install python3-cryptography
```

#### hardware-wallet support

If you would like hardware wallet support,
[see this](https://github.com/spesmilo/electrum-docs/blob/master/hardware-linux.rst).


### Running from tar.gz

If you downloaded the official package (tar.gz), you can run
Electrum from its root directory without installing it on your
system; all the pure python dependencies are included in the 'packages'
directory. To run Electrum from its root directory, just do:
```
$ ./run_electrum
```

You can also install Electrum on your system, by running this command:
```
$ sudo apt-get install python3-setuptools python3-pip
$ python3 -m pip install --user .
```

This will download and install the Python dependencies used by
Electrum instead of using the 'packages' directory.
It will also place an executable named `electrum` in `~/.local/bin`,
so make sure that is on your `PATH` variable.


### Development version (git clone)

_(For OS-specific instructions, see [here for Windows](contrib/build-wine/README_windows.md),
and [for macOS](contrib/osx/README_macos.md))_

Check out the code from GitHub:
```
$ git clone https://github.com/spesmilo/electrum.git
$ cd electrum
$ git submodule update --init
```

Run install (this should install dependencies):
```
$ python3 -m pip install --user -e .
```

Create translations (optional):
```
$ sudo apt-get install gettext
$ ./contrib/locale/build_locale.sh electrum/locale/locale electrum/locale/locale
```

Finally, to start Electrum:
```
$ ./run_electrum
```

### Run tests

In this fork the tests run only through the shared machine's test queue, in Docker:
`make -C contrib/platurum/tests test-full`, or a single file with
`make -C contrib/platurum/tests test-files FILES="tests/test_bitcoin.py"`.

## Creating Binaries

- [Linux (tarball)](contrib/build-linux/sdist/README.md)
- [Linux (AppImage)](contrib/build-linux/appimage/README.md)
- [macOS](contrib/osx/README.md)
- [Windows](contrib/build-wine/README.md)
- [Android](contrib/android/Readme.md)


## Contributing

Any help testing the software, reporting or fixing bugs, reviewing pull requests
and recent changes, writing tests, or helping with outstanding issues is very welcome.
Implementing new features, or improving/refactoring the codebase, is of course
also welcome, but to avoid wasted effort, especially for larger changes,
we encourage discussing these on the issue tracker or IRC first.

Besides [GitHub](https://github.com/spesmilo/electrum),
most communication about Electrum development happens on IRC, in the
`#electrum` channel on Libera Chat. The easiest way to participate on IRC is
with the web client, [web.libera.chat](https://web.libera.chat/#electrum).

Please improve translations on [Crowdin](https://crowdin.com/project/electrum).
