# Platurum release key

One developer key signs every public Platurum APK (the website, F-Droid if possible) and is the app-signing key in
Google Play; a separate upload key signs the AAB sent to Play. Together with the package name the developer key
identifies the app forever: an APK signed by another key cannot update an installed one.
The debug key of the test builds (`android_debug.keystore`, password `unsafepassword`) never signs anything public.

`release-key.sh` creates a key, checks it, pins the signing image, signs an APK or an AAB, and verifies a signed file.
Everything that touches the key runs in an offline container (`--network none`, never pulled) with this uid, a
read-only root, no capabilities, a core size limit of 0, and only the mounts it needs: the keystore (read-only), the
input or the certificate (read-only), one staging directory, and for the token the PC/SC daemon's socket directory (read-only) or a SoftHSM store (ykman, The token: the PC/SC socket directory and the key's certificate and keystore files, read-only). The docker daemon must be local (a unix socket):
`DOCKER_HOST` or a docker context pointing anywhere else is refused, because the password travels to the daemon
through the docker CLI's standard input. `Makefile` next to the script runs the same commands for the maintainer.

## From a fresh clone (make)

On the maintainer's own computer, alone, with nothing of the build machine:

1. `git clone` the code repository (<https://github.com/Perlover/platurum>) and `cd` into it.
2. Prerequisites: git, GNU make and Docker Engine running as root (the usual `docker.io` / `docker-ce` packages, this
   user in the `docker` group). Rootless Docker and Docker Desktop map uids differently; `create` then refuses or fails.
3. Review what you cloned: `git log -1` is the commit you mean, and in `contrib/platurum/release/release-key.sh` the
   line `KEY_IMAGE=eclipse-temurin@sha256:…` names the key image: the official eclipse-temurin 21 JRE image on Docker
   Hub, by the digest of its content. It is the only image `create` and `check` run; a tag or a Dockerfile cannot
   stand in for it.
4. `make -C contrib/platurum/release image` — the only step that uses the network: it downloads that image by its
   digest (once; nothing when it is present) and tags it `platurum-release-jre:…` so that `docker image prune`
   keeps it.
5. `make -C contrib/platurum/release key` — the developer key; `make -C contrib/platurum/release upload-key` — the Play
   upload key. Both go to `KEY_DIR`, by default `~/.local/share/platurum-release/` (made 0700); another one with
   `KEY_DIR=/absolute/path` on the make command line (`DIR=` is refused, not ignored). A home-directory backup tool
   usually copies `~/.local/share`: exclude `platurum-release` from it, or choose a `KEY_DIR` it does not cover. A
   second run into the same directory refuses and changes nothing. The password is generated (43 characters) and
   written only into `NAME.password`; `PASSWORD_MODE=tty` asks for a typed one instead (stored too). Only values
   given on the make command line count: `KEY_DIR` or `PASSWORD_MODE` exported in the shell are ignored, except
   inside an exported `MAKEFLAGS` or `GNUMAKEFLAGS`, whose definitions make reads as command-line values. No make
   variable ever takes a password.
6. `make -C contrib/platurum/release verify` — opens each key with its password file and proves it: one private-key
   entry, the DN `CN=Platurum, O=Perlover Traffic s.r.o.`, RSA 4096, the private key matching the certificate, and
   `NAME.cert.pem` and `NAME.cert-sha256` being that certificate. Any mismatch fails with its own line.
7. KeePass (a group that is not exposed to Secret Service): one entry per key, `developer` and `upload`. The entry's
   password is the content of `NAME.password` (copy it with a clipboard tool without the final newline, e.g. `xclip
   -r -selection clipboard < NAME.password` or `wl-copy -n < NAME.password`, and clear the clipboard after pasting; a
   clipboard manager or the desktop's clipboard history keeps its own copy — pause or clear it; `cat` would leave the
   password in the terminal's scrollback); attach `NAME.p12`; put `NAME.cert-sha256` (the public fingerprint) and `NAME.cert.pem`
   into the notes or as attachments — they are public. Then the copy off this computer (Backups, below).
8. Restore test before deleting anything: in a new directory (`mkdir -m 700`), save from KeePass only `NAME.p12` and
   the public `NAME.cert.pem` and `NAME.cert-sha256` — no password file — and `chmod 600 NAME.p12` (KeePass saves
   attachments as 0644, and `check`/`sign` refuse that). Then `make -C contrib/platurum/release verify KEY_DIR=<that
   directory>`: with no `NAME.password` there it asks for each key's password at the terminal; paste it from the
   KeePass entry, which tests the copy of the password you keep. Then delete that directory.
9. Removal comes last, in this order: the KeePass entries and the copy off this computer, both checked (steps 7–8);
   the PEPK export of the developer key for Play App Signing (Google Play, below; it needs `developer.p12`); the
   import into both YubiKeys and a `make token-check` of each on a signing machine (The token, below, steps 2–8:
   the import and the check need the token image and the polkit rule); only then `rm` the `NAME.p12` and `NAME.password` files of
   `KEY_DIR` on this computer. On an SSD or a journaling file system `rm` is not erasure (no tool here promises
   that; `shred` does not either). The keystore is encrypted with its password; full-disk encryption is what
   protects both at rest.
10. On the machine that signs: bring `NAME.p12`, `NAME.cert.pem` and `NAME.cert-sha256` into a 0700 `KEY_DIR` there
    from KeePass (with no password file there, `sign --password-tty` asks for the password), or with `scp` from this
    computer before step 9 (with `NAME.password`, for unattended signing); never through Syncthing or another synced
    folder. `chmod 600` the keystore and the password file. Then build the signing image yourself from the commit you
    reviewed and pin the ID that build printed (The image pin, below): `make -C contrib/platurum/release pin KEY_DIR=…
    SIGN_IMAGE=sha256:… REVIEWED_ID=sha256:…` (the same ID twice; `KEY_NAME=upload` for the upload key), and sign.
    Without a pin, `sign` refuses and names this step.

`make -C contrib/platurum/release help` lists the targets. With the developer key in a YubiKey, signing needs no
keystore and no password file on the machine that signs (The token, below). Two more targets for Google Play:
`make -C contrib/platurum/release password-file` (once: the upload key's password into `KEY_DIR/upload.password`, for
`make release SIGN=aab` — Where the key and the password live) and `make -C contrib/platurum/release pepk PEPK_JAR=…
ENC_KEY=… OUT=…` (PEPK, Google Play). For the release in parts: `release SIGN=aab|apk`, `release-export`,
`release-finish` (The release command). The selftest needs the builder image, a
token image and a test APK, so it runs on the build machine only (Selftest, below).

```
release-key.sh image
release-key.sh create --dir DIR --name developer --password generate
release-key.sh create --dir DIR --name upload    --password generate
release-key.sh check  --dir DIR --name developer
release-key.sh password-file --dir DIR --name upload
release-key.sh pepk   --dir DIR --name developer --jar /abs/pepk.jar --enc-key /abs/encryption_public_key.pem \
                      --out /abs/developer-pepk.zip
release-key.sh pin    --expect DIR/developer.cert-sha256 --image sha256:<the ID your build printed> \
                      --reviewed sha256:<the same ID>
release-key.sh sign   --keystore DIR/developer.p12 --name developer --expect DIR/developer.cert-sha256 \
                      --password-file DIR/developer.password  Platurum-unsigned.apk  Platurum.apk
release-key.sh sign   --keystore DIR/upload.p12 --name upload --expect DIR/upload.cert-sha256 \
                      --password-file DIR/upload.password  Platurum-unsigned.aab  Platurum.aab
release-key.sh verify --expect DIR/developer.cert-sha256 Platurum.apk
release-key.sh token-image    --expect DIR/developer.cert-sha256
release-key.sh token-polkit
release-key.sh token-import   --dir DIR --name developer
release-key.sh token-ykman    --expect DIR/developer.cert-sha256 piv-info    (and the other ykman operations, The token)
release-key.sh token-pin-file --dir DIR --name developer
release-key.sh token-check    --expect DIR/developer.cert-sha256
release-key.sh sign --token   --expect DIR/developer.cert-sha256 --pin-file DIR/developer.token-pin \
                              Platurum-unsigned.apk  Platurum.apk
```

The selftest is not in this list: it runs only as `make -C contrib/platurum/release selftest` (Selftest, below).

## What `create` makes

| File | Content | Mode |
|---|---|---|
| `NAME.p12` | PKCS12 keystore, RSA 4096, alias NAME, validity 12000 days, DN `CN=Platurum, O=Perlover Traffic s.r.o.` | 0600 |
| `NAME.password` | the keystore password, one line (generated: 43 characters `[A-Za-z0-9]` from the kernel CSPRNG) | 0600 |
| `NAME.cert.pem` | the public certificate | 0644 |
| `NAME.cert-sha256` | the certificate's SHA-256, 64 hex digits; the public fingerprint | 0644 |

`pin` adds `NAME.image-id` (0644) on the machine that signs; `token-pin-file` adds `NAME.token-pin` (0600) there.

The DN is permanent and public: every signed release carries it.

`create` never overwrites a file (an existing `NAME.image-id` included) and refuses a DIR inside a git work tree or a
git dir (any `.git` above it, or git itself says so), inside a Syncthing folder (a `.stfolder` above it), owned by
another uid, or writable by group or others: a key there would be committed, copied off the machine or replaced
without anyone deciding it. Without the key image it refuses before it creates anything. The keystore is placed
last, so `NAME.p12` never exists without its companions: the certificate, the fingerprint and, when the password is
stored, the password file. The password reaches keytool only through the container's standard input; it is never
printed.

Password modes:
- `--password generate` — the script makes the password and writes it into `NAME.password` only.
- `--password tty` — typed twice at the terminal, never echoed; at least 16 printable ASCII characters, no leading or
  trailing space. With `--store-password` it is written into `NAME.password`; without it no password file exists and
  every `sign` and `check` asks for it at the terminal.

## What `check` proves

`check --dir DIR --name NAME` (`make verify`) runs the key image offline with two read-only mounts, `NAME.p12` and
`NAME.cert.pem`, and the password from `NAME.password` (or typed, when there is no password file) on standard input.
It demands: the keystore opens; exactly one entry, alias NAME, a private-key entry; owner and issuer both the DN above;
`4096-bit RSA key`; one certificate whose SHA-256 equals `NAME.cert-sha256`; the first certificate in `NAME.cert.pem`
being that certificate (equal DER digests; anything after that first certificate is not read); and a certificate
request that keytool signs with the private key verifies against the certificate's public key (openssl), so the
private key matches the certificate without ever leaving the keystore. It writes nothing. Before it reads any secret
(it reads the public `NAME.cert-sha256` first) it refuses a keystore or password file that is not a regular file of
this uid with no permission bits for group or others (0600 or 0400; the message names those two, any owner-only mode
passes), a symlink included, an empty password file, and a key directory inside a git work tree or a Syncthing folder;
a password file without a final newline is read as its one line.

## The image pin

Two images touch the keys, and nothing runs by a tag:
- the key image (`KEY_IMAGE` in `release-key.sh`, a public JRE image by digest) for `create` and `check`; it is the
  same on every machine and changes only by a reviewed code change of that line;
- the signing image (apksigner, zipalign, jarsigner: an image built from `contrib/android/Dockerfile`, the builder
  image of the APK builds) for `sign` and `verify`, pinned per key and per machine.

`pin --expect DIR/NAME.cert-sha256 --image IMAGE --reviewed ID` (`make pin SIGN_IMAGE=… REVIEWED_ID=…`) is the step
after a review, and ID must be the ID of an image you built yourself from the commit you reviewed. In a fresh clone
checked out at that commit, read `contrib/android/Dockerfile` and the files it copies, then build it there with a
command of your own, without a tag (`contrib/android/build.sh` tags its image `electrum-android-builder-img-platurum`,
which every APK build moves): `docker build -q --no-cache --build-arg UID="$(id -u)" --file contrib/android/Dockerfile .`
(`-q` prints only the image's ID; `--no-cache` reuses no layer from an earlier build on that machine). The `-q` form is
not measured by the selftest: with a buildx builder of the `docker-container` driver it prints an ID that never reaches
the local image store, and `pin` then refuses "not found" — use the default builder (`docker buildx use default`). What
the review fixes, and what it does not: the Dockerfile pins the hashes of the NDK, the SDK command-line tools and Ant,
but `build-tools` (apksigner, zipalign) come through `sdkmanager` from Google while the image builds — the review fixes
their version (36.0.0), not their bytes; the pin then fixes the bytes you built.
Pass that ID as IMAGE and as ID. Never take the ID from the shared tag (`docker image inspect …
electrum-android-builder-img-platurum:latest`): it says only what was built last on that machine, because every APK
build there (`contrib/android/build.sh`) rebuilds that tag from whatever tree it runs in and labels no commit. `pin`
refuses when IMAGE is not exactly the reviewed ID now (when IMAGE is a tag: it moved after the review), and an image
without the signing tools. Then it tags the ID `platurum-release-signer:<the 64 hex of the ID>` — one tag per ID, never moved, so that
`docker image prune` keeps a pinned image after a rebuild moves the builder tag — and only then writes the ID into
`NAME.image-id` (0644). Running it again with the same ID writes nothing and restores a lost tag; with another
reviewed ID it re-pins. `sign` and `verify` read `NAME.image-id` next to the `--expect` file and run only that ID: the
APK build (`contrib/android/build.sh`) rebuilds the builder tag from whatever tree it builds, so a changed Dockerfile
or build input would otherwise reach the key at the next `sign`. The pin must be owned by this uid and not writable
by group or others; when the image under the pinned ID no longer exists, `sign` and `verify` refuse.

`docker image prune -a` removes even tagged images that no container uses: the key image comes back with
`make image`, the signing image with a rebuild, a review and a new `pin`. If Docker Hub one day stops serving the
digest, the key image changes only by a reviewed change of the `KEY_IMAGE` line, never by a tag.

Signing is always a separate step after `contrib/android/build.sh qml <arch> release-unsigned`: the build container
(hundreds of build dependencies) never sees the key or the password, and never builds the image the key is used with.

## What `sign` and `verify` check

`sign` refuses an existing OUT, a keystore or password file that is not 0600/0400 and owned by this uid, or that lives
in a git or Syncthing folder, and a missing, malformed or writable image pin. It signs into a staging directory next
to OUT and moves the file to OUT only after it has verified; any failure (a foreign key, a wrong password, a
mismatch) leaves nothing at OUT.

- APK: the input must already be aligned (`zipalign -c -P 16 4`; an unaligned input is refused, never re-aligned,
  because a re-aligned file is no longer the build that was made). Signed with APK Signature Scheme v2 and v3 (no v1:
  the minimum Android version is 8.0, API 26; no v4) and `--alignment-preserved true`: every zip entry keeps its
  offset, which F-Droid's apksigcopier needs. Verified: v2 and v3 present, exactly one signer, no v1 signature
  files, the signer certificate's SHA-256 equal to the expected file. The entry list and apksigner's output are read
  apart, so an entry name cannot pass for a line of apksigner's output.
- AAB: refused if already signed (any size of bundle); signed with `jarsigner` (SHA256withRSA, SHA-256 digests).
  Verified: `jarsigner -verify -strict` exits 4 exactly (a self-signed certificate and nothing else: an entry added
  after signing gives 20), one signer certificate, its SHA-256 equal to the expected file.

`verify` is the same check without the key and the password; anyone with the public fingerprint and their own pin
of a trusted image can run it.

## Where the key and the password live

| Option | Who can read the key and the password | Who can sign |
|---|---|---|
| A. DIR outside any git tree and Syncthing folder, e.g. `~/.local/share/platurum-release/` (0700), password file in it (`generate`, or `tty --store-password`) | every process of this uid (unattended jobs included) and root | any process of this uid, unattended |
| B. As A, but `--password tty` without storing it | the keystore: this uid and root. The password: at rest only the person who knows it; while it is typed and the sign runs, it passes through this uid's terminal, the script and the docker CLI, where any process of this uid or root can catch it | only a person at a terminal |
| C. A separate system user owns DIR; this uid may run only `sign` through a sudo rule | that user and root — and this uid as long as it is in the `docker` group: that group is root-equivalent (a container can mount any path), so this uid can copy the key unless it leaves the group, which the APK builds need | that user, or this uid through the sudo rule |
| D. The developer key in a YubiKey (The token, below); `NAME.token-pin` (0600) in `KEY_DIR` | nobody: the private key never leaves the token. The PIN: every process of this uid and root (the file) | any process of this uid, but only while the token is inserted and touched (touch policy `always`: one touch per signature); with the polkit rule also processes of this uid outside the desktop session (cron, containers). Three wrong PINs block the token's PIV (PUK unblocks) |

Never put DIR inside the code repository: the build container mounts it.

**The upload key's password file** (`make -C contrib/platurum/release password-file`, BR-252): the owner types the
password of the EXISTING upload key twice; it is proven to open `upload.p12` (the same proof as `check`) and only then
written to `KEY_DIR/upload.password`, mode 0600 (never over an existing file; `KEY_DIR` outside any git work tree and
Syncthing folder). Option A for the upload key: **from then on any process of this user (and root) can read that file
and sign an AAB with the upload key**, unattended — which is what `make release SIGN=aab` needs to run from the phone,
through the chain, without a prompt. What such a process can do with it: upload a bundle signed with the upload key to
Google Play, where the Play upload API key (a separate key, BR-365) still decides what may be uploaded. If the file or
the key leaks, Play support resets the upload key (a new `upload-key`, its certificate uploaded in Play Console); the
app-signing (developer) key, which nothing can replace, stays on the token and never in a file. Delete
`upload.password` to go back to typing it (`SIGN=both` then asks for it; `SIGN=aab` refuses).

## The token

The developer key can live in a YubiKey 5 (PIV slot 9c), imported from the `.p12` that KeePass keeps; a second YubiKey
holds the same key as a spare. The token signs; the key never leaves it; the PIN is in a file on each signing machine;
the token is inserted only to sign. **Every `ykman` operation runs in the token image, offline** (`--network none`; mounted:
the host's pcscd socket directory and, for the import, the key's certificate and keystore files, read-only — nothing else),
so the computer needs no `ykman` of its own: Docker, the distribution's pcscd and the polkit rule (step 3) are all. Every
command below runs as yourself, from the top of the code clone; `make … token-polkit` asks before it uses `sudo` once.
Each `make … token-*` that talks to a token wants exactly ONE YubiKey inserted.

1. **Buy two YubiKey 5 with firmware 5.7.4 or newer** (RSA 4096 in PIV needs 5.7; the firmware never updates). "YubiKey
   5" is a series, not a firmware: buy from Yubico or with a written "firmware 5.7.4+"; not FIPS. On arrival (after
   steps 2–3) `make -C contrib/platurum/release token-info` (line `Firmware version`); below 5.7.4, return it.
2. **Host tools and the token image.** `pcscd` (the distribution's package, started by its socket) and Docker Engine as
   root (rootless Docker or Docker Desktop give pcscd another uid or no socket; `token-check` then names the cause). No
   `ykman`, no `pipx`: a `ykman` installed earlier is not used (it may stay or go). A running `gpg-agent`/`scdaemon` may
   hold the reader (a GPG key on another YubiKey): `gpgconf --kill scdaemon` first. **Never run pcscd with `--debug` or
   `--apdu`** while importing (its log would hold the private key itself: the import passes the key to the token through
   pcscd, as any import does) or signing (the PIN). The token image is the pinned signing image plus ykcs11 (Yubico's
   PKCS#11 module), pkcs11-tool, pkcs11-spy, SoftHSM and ykman 5.6.1: read `Dockerfile.token` first (the build runs it),
   then `make -C contrib/platurum/release token-image` (the network: apt from `snapshot.debian.org` only; its build log on
   the terminal shows every `Get:` line), and pin the ID it printed: `make … pin SIGN_IMAGE=sha256:… REVIEWED_ID=sha256:…`.
   ykman comes from Debian's trixie snapshot: `python3-ykman` 5.6.1 checked by its sha256, its dependencies (among them
   `python3-cryptography`, which decrypts the `.p12`, and `python3-pyscard`, which talks to pcscd) at the snapshot's
   versions through its signed index; the command-line part is copied from that snapshot's `yubikey-manager` `.deb`
   (checked by its sha256; the package itself is not installed, it would bring a pcscd, systemd and polkitd into the
   image). The build prints `ykman --version` and one sha256 of the copied files. The image also carries a second PC/SC
   client of protocol 4:4 for pcscd older than 2.3.0 (this distribution's 2.0.3): the token containers use it only when
   pcscd refused the image's own client (4:5). A token image of another `Dockerfile.token` than the checkout's is refused
   by every token command: rebuild and re-pin.
3. **The polkit rule (once on each machine that touches a token):** `make -C contrib/platurum/release token-polkit`.
   pcscd lets only the processes of the active desktop session at the token; the token containers have no session and are
   refused ("pcscd refused this process (polkit, 0x8010006a)"). The target reads your user name (`id -un`) and which form
   your polkit reads (`pkaction --version`: `0.105` and older read only `.pkla` files, anything newer — e.g. `124` —
   JavaScript rules), prints the whole file and its path, and asks `[y/N]`; only `y` runs one `sudo` that installs it
   (0644) — and never over another file: the same file already there → "already installed", nothing asked; a different
   one → refused with the difference. When your user cannot read the directory (polkit's own often are root's), root
   checks it after `y`. It ends with the command that removes the rule. By hand, the same two forms:
   `/etc/polkit-1/localauthority/50-local.d/60-platurum-pcsc.pkla`:
   ```
   [Platurum: allow YOUR-USER to reach the token]
   Identity=unix-user:YOUR-USER
   Action=org.debian.pcsc-lite.access_pcsc;org.debian.pcsc-lite.access_card
   ResultAny=yes
   ResultInactive=yes
   ResultActive=yes
   ```
   or `/etc/polkit-1/rules.d/60-platurum-pcsc.rules`:
   ```
   polkit.addRule(function(action, subject) {
       if ((action.id == "org.debian.pcsc-lite.access_pcsc" ||
            action.id == "org.debian.pcsc-lite.access_card") &&
           subject.user == "YOUR-USER") {
           return polkit.Result.YES;
       }
   });
   ```
   From then on any process of this uid (cron jobs and containers included) can reach an inserted token; only the touch
   still stops it — the PIN is in a file this uid reads (step 6) — so remove the token after signing. `--disable-polkit`
   (every user of the machine) and a host-side relay are not used.
4. **Before the import, on each new token, change the factory secrets** (all three are public):
   `make -C contrib/platurum/release token-change-pin` (6–8 characters; the factory PIN is `123456`),
   `make … token-change-puk` (factory `12345678`), `make … token-change-management-key` (`--generate --protect`: a random
   management key kept on the token behind the PIN); ykman asks for every value on the terminal. **Give both tokens the
   same PIN**: the PIN file is one per key (step 6), and the spare token must open with it (the PUKs may differ). Put the
   PIN and the PUK into the KeePass entry of the developer key. Check with `make … token-piv-info` (PIN and PUK tries
   3/3, the management key stored on the token, protected by PIN). Three wrong PINs block the PIV PIN (the PUK unblocks
   it: `make … token-unblock-pin`); three wrong PUKs leave only `make … token-piv-reset`, which erases every PIV slot —
   then the second token and the KeePass `.p12` are what is left.
5. **Import** — on the computer that has `developer.p12` (before step 9 of the fresh clone; steps 2–4 done there):
   insert ONE token and run `make -C contrib/platurum/release token-import`. A first container (no secret yet) checks
   ykman (5.5+), exactly one YubiKey, its firmware (5.7+) and slot 9c; then a second one, on your terminal, runs `ykman
   piv keys import --pin-policy once --touch-policy always 9c developer.p12` and `ykman piv certificates import --verify 9c
   developer.cert.pem`; ykman itself asks for the keystore password (paste it from the KeePass entry, never `cat` it), the
   management key or the PIN, the PIN again, and a touch (the line "TOUCH the token after the PIN (1 of 1)", then
   ykman's own "Touch your YubiKey"). It reads the slot back and ends with "token: slot 9c certificate SHA-256 … (=
   …/developer.cert-sha256); PIN policy once, touch policy always". The policies are fixed at import: PIN `once` (Java's
   PKCS#11 provider cannot enter the PIN before each signature), touch `always` — every signature needs a touch: two per
   APK (schemes v2 and v3), one per AAB, and there is no window in which a program of this uid signs untouched. Run `make
   … token-import` again on the same token: it must refuse "slot 9c is occupied" before asking anything. Repeat with the
   second token, which has the same PIN (step 4). **A stopped import:** stopped before the key was written, the slot is
   empty — run it again; stopped after the key (a mistyped PIN, a missed touch), the next run says "holds the key of
   developer.cert.pem without its certificate … adding the certificate only" (it proves first that the key in the slot is
   this certificate's) and asks only for the PIN and the touch. A key in slot 9c that is not this certificate's, or one
   with other policies, is refused; `make … token-slot-clear` deletes slot 9c's certificate and key after proving they are
   the developer key's and after a `y` (the other slots, the PIN, the PUK and the management key stay). The decrypted key
   exists only inside the offline ykman container and in the APDU that pcscd hands to the token (step 2).
6. **The PIN file** — on each signing machine: `make -C contrib/platurum/release token-pin-file` asks for the token PIN
   twice (no echo, not in the shell history) and writes `KEY_DIR/developer.token-pin` (0600) — one file per key, the
   PIN of both tokens. The same rules as for a password file: refused when group- or other-readable, in a git tree or
   a Syncthing folder; `.gitignore` ignores `*.token-pin`. Before every signing the file must be exactly the PIN —
   6–8 printable characters, not `123456` —
   and at most one final newline; anything else (a second line, an empty first line, a NUL) is refused before the
   token sees it (the signer would present the first line and burn a try). To change it, remove it and run
   `token-pin-file` again: it never overwrites a file.
7. **The ykman operations** — each one `make -C contrib/platurum/release <target>` with one token inserted, ykman in the
   token image asking on your terminal: `token-info` (ykman's version, the inserted tokens, `ykman info`),
   `token-piv-info`, `token-change-pin`, `token-change-puk`, `token-change-management-key`, `token-unblock-pin`,
   `token-piv-reset` (first prints `piv info` and whether slot 9c holds the developer key, then ykman's own `[y/N]`),
   `token-slot-clear` (step 5), `token-cert-export OUT=/abs/developer.cert.pem` (writes slot 9c's certificate, only if it
   is `developer.cert-sha256`'s, never over a file). They need the token image pinned for the key (step 2) and the polkit
   rule (step 3). Not offered: `ykman --version`/`type -a ykman` (the image pins it), `list --serials` with `--device`
   (insert one token), and any option that would take a secret on the command line.
8. **Check before the first signing, without a PIN:** insert the token, `make -C contrib/platurum/release token-check`.
   It prints the PC/SC client it used and "token ok: slot … holds the certificate SHA-256 …", or the cause: no pcscd
   socket, the polkit refusal (step 3), a protocol refusal, no token with that certificate ("insert the token"), more
   than one ("leave one token inserted"), the final PIN try or a locked PIN, or no answer within 30 s.
9. **Prove the PIN guard on each token, once:** enter one wrong PIN on purpose — `make … token-change-pin`, type a
   wrong value as the current PIN, and a throwaway new one, and let it fail (it must say the PIN is wrong; `make …
   token-piv-info` then shows 2 tries left — had it succeeded, the PIN changed: set the old one back) — then `make …
   token-check` must print the warning "the token reports a wrong PIN entered before (PIN count low)". The next right
   PIN (the first `make … token-sign`, or `token-change-pin` with the right current PIN) restores 3 tries. **If
   `token-check` did not warn, the guard is dead on that token** (the module does not report the PIN counter): read
   `make … token-piv-info` before every signing.
10. **Sign:** `make -C contrib/platurum/release token-sign IN=/abs/Platurum-unsigned.apk OUT=/abs/Platurum.apk` (an
    `.aab` the same way, but only one meant for the token's key: the Play bundle is signed with the upload key, a
    file — `release-key.sh sign --keystore DIR/upload.p12 …`, above). Before the PIN is presented the tool finds
    exactly one certificate on the inserted tokens equal to `developer.cert-sha256` and stops otherwise; a token at its
    final try or locked is never given the PIN. Then one login and **a touch at each line `TOUCH the token now (1 of 2) /
    Коснитесь токена (1 из 2)`, then `(2 of 2)`** (an AAB: `(1 of 1)`): a line appears when its signing operation starts,
    and the token waits for the touch inside the call that follows within milliseconds; the token's own wait is about 15 s
    (firmware) — a missed touch fails the signing ("signing failed …", exit 1; not a PIN refusal), run it again. APK
    Signature Scheme v2 + v3 with the zip layout preserved (the APK is byte for byte the one the `.p12` would sign), and
    the same verification as `sign`. A refused PIN stops at once (exit code 3, "one try used, not retried"): look at
    `make … token-piv-info`, then remove `KEY_DIR/developer.token-pin` and write it anew (step 6); never loop. The
    release command ("The release command" below) calls `release-key.sh sign --token` directly (make turns every failure
    into 2), shows the same TOUCH lines, and stops at the first non-zero exit before the next file. Remove the token
    after signing: with the PIN policy `once` the PIV applet stays unlocked while the token is inserted. The touch lines
    come from pkcs11-spy inside the signing container, whose record (C_Login's PIN included) never leaves that container:
    only the fixed line passes to the terminal.

**A rehearsal without a token**: SoftHSM, a software token in a directory, with a key made for it only — never the real
`.p12` (a 6–8 character PIN is all that would protect it there). The commands below run as written from the top of
the main checkout on the signing machine (bash), after step 2 (the token image exists):

1. `R=$(mktemp -d -p /tmp)` — every file of the rehearsal goes there, outside HOME (a SoftHSM store in HOME, inside it or
   containing it, or holding a socket, is refused: it is mounted read-write next to the PIN).
2. `make -C contrib/platurum/release key KEY_DIR="$R/keys"` — an invented developer key (`developer.p12`, its generated
   password, `developer.cert.pem`, `developer.cert-sha256`).
3. `docker image ls --no-trunc platurum-release-token` — the token image's ID (column IMAGE ID, `sha256:` and 64 hex);
   then `TID=sha256:…` with that ID pasted, and pin it for the invented key:
   `make -C contrib/platurum/release pin KEY_DIR="$R/keys" SIGN_IMAGE="$TID" REVIEWED_ID="$TID"`.
4. `make -C contrib/platurum/release token-pin-file KEY_DIR="$R/keys"` — type an INVENTED PIN twice (6–8 printable
   characters, not `123456`). Never the token's real PIN: the import below hands this PIN to `softhsm2-util` and
   `pkcs11-tool` on their command line inside the container, where any process of that container can read it.
5. The store, then the import (the SO PIN is random, made inside the container and forgotten):
   ```
   mkdir -m 700 "$R/hsm"
   docker run --rm --network none --user "$(id -u):$(id -g)" --read-only --tmpfs /tmp -e HOME=/tmp --cap-drop ALL \
       --security-opt no-new-privileges -v "$R/hsm:/softhsm:rw" -v "$R/keys:/k:ro" --entrypoint /bin/bash "$TID" -c '
       set -euo pipefail
       M=/usr/lib/x86_64-linux-gnu/softhsm/libsofthsm2.so
       printf "directories.tokendir = /softhsm\nobjectstore.backend = file\nlog.level = ERROR\n" > /tmp/softhsm2.conf
       export SOFTHSM2_CONF=/tmp/softhsm2.conf
       P=$(head -n 1 /k/developer.token-pin); SO=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d " \n")
       softhsm2-util --init-token --free --label rehearsal --so-pin "$SO" --pin "$P" >/dev/null
       openssl pkcs12 -in /k/developer.p12 -nodes -nocerts -passin file:/k/developer.password | openssl pkey -outform DER -out /tmp/k.der
       openssl x509 -in /k/developer.cert.pem -outform DER -out /tmp/c.der
       pkcs11-tool --module "$M" --token-label rehearsal --login --pin "$P" --write-object /tmp/k.der --type privkey \
           --id 02 --label "Private key for Digital Signature" >/dev/null
       pkcs11-tool --module "$M" --token-label rehearsal --login --pin "$P" --write-object /tmp/c.der --type cert \
           --id 02 --label "X.509 Certificate for Digital Signature" >/dev/null
       echo imported'
   ```
   (`mkdir` first: a directory docker creates for `-v` belongs to root, and the store must be yours.)
6. `bash contrib/platurum/release/release-key.sh token-check --expect "$R/keys/developer.cert-sha256" --module softhsm --softhsm-dir "$R/hsm"`
   — "token ok: slot … holds the certificate SHA-256 …" (no PIN used).
7. An unsigned, aligned APK to sign — a release build of `contrib/platurum/build-release-apk.sh`, e.g. the newest one.
   Its build area `.apk-build/` lies in the MAIN checkout (next to its `.git` directory), never in a linked worktree or
   another clone; from the top of the main checkout:
   `APK=$(ls -1t .apk-build/release/out/*/Platurum-*-release-unsigned.apk | head -n 1)` (from anywhere else, put the
   main checkout's path before `.apk-build`), then
   `bash contrib/platurum/release/release-key.sh sign --token --expect "$R/keys/developer.cert-sha256" --pin-file "$R/keys/developer.token-pin" --module softhsm --softhsm-dir "$R/hsm" "$APK" "$R/signed.apk"`
   — the two TOUCH lines (SoftHSM needs no touch: they show only when each operation starts), then "signed with the
   token and verified". (`make token-sign` cannot do this: it has no `--module` or `--softhsm-dir`.)
8. `bash contrib/platurum/release/release-key.sh verify --expect "$R/keys/developer.cert-sha256" "$R/signed.apk"` —
   "verified" and the invented certificate's SHA-256 (`make verify` is another thing: the check of a key directory).
9. `rm -rf "$R"`.

The same store rehearses the whole release command ("The release command", a rehearsal). The import itself (step 5) has
no rehearsal: ykman speaks only to a real token through pcscd.

The Play upload key stays a file (`sign --keystore …`): Play support resets a lost upload key; the token is for the
developer key, which nothing can replace.

Lost or broken token: sign with the second token; buy a new one, give it the same PIN (step 4) and import from the
KeePass `.p12` (step 5) from a new 0700 directory holding `developer.p12` (`chmod 600`), `developer.cert.pem`,
`developer.cert-sha256` **and `developer.image-id`** (the token image's pin, copied from `KEY_DIR`; without it every token
command refuses "image pin … is not a regular file" — or pin the token image for that directory: `make … pin
KEY_DIR=<that directory> SIGN_IMAGE=… REVIEWED_ID=…`): `make … token-import KEY_DIR=<that directory>`; delete it
afterwards. No `developer.cert.pem` on this computer: with the surviving token alone inserted, `make …
token-cert-export OUT=<that directory>/developer.cert.pem` (it writes the certificate only if it is
`developer.cert-sha256`'s). Locked PIN: `make … token-unblock-pin` with the PUK; it sets a new PIN — give it the PIN the
other token has, so the PIN files stay right (any other PIN must go on both tokens, into a PIN file written anew on every
signing machine, and into KeePass). Both tokens lost: the KeePass `.p12` still signs with `sign --keystore`.

**Signing the website APK on another computer** (BR-366, e.g. the laptop with the second token while travelling). This
computer builds; the laptop only signs; this computer checks and files the result. From our side:
1. Here: `make -C contrib/platurum/release release TAG=vX.Y.Z SIGN=aab` (Google Play's AAB; the unsigned APK is kept),
   then `make -C contrib/platurum/release release-export TAG=vX.Y.Z EXPORT=<a folder the laptop sees, e.g. Syncthing>`:
   it writes `Platurum-X.Y.Z-arm64-v8a-unsigned.apk` and its `.sha256` there and prints the next two commands.
2. On the laptop, in a checkout of the SAME commit of this repository (its `release-key.sh` and its own token image,
   built and pinned there from that commit's `Dockerfile.token`, build-tools 36.0.0; another apksigner may lay out the
   signing block differently and step 3 refuses it): `sha256sum -c Platurum-X.Y.Z-arm64-v8a-unsigned.apk.sha256` in
   that folder, then `make -C contrib/platurum/release token-sign IN=<folder>/Platurum-X.Y.Z-arm64-v8a-unsigned.apk
   OUT=<folder>/Platurum-X.Y.Z-arm64-v8a.apk` (the token, its PIN file and the polkit rule there as in steps 1–8).
   The `.pin-refused` guard of the release command does not exist for a direct `token-sign`: after "the token refused
   the PIN", look at `token-piv-info` before the next try.
3. Here, once Syncthing brought the file back: `make -C contrib/platurum/release release-finish TAG=vX.Y.Z
   SIGNED=<folder>/Platurum-X.Y.Z-arm64-v8a.apk`. The file is copied first; the copy must be OUR kept unsigned build
   byte for byte plus one v2 + v3 signing block whose only signer, in both schemes, is the developer certificate
   (`apk-entries.py`), and must verify (`release-key.sh verify`). The file that travelled to the laptop is never the
   reference. Then the APK's code is logged and `Platurum-X.Y.Z-apk/` placed (The release command).

## The release command

One command turns a tag into the signed release files: `release-tag.sh` next to this file, or
`make -C contrib/platurum/release release TAG=vX.Y.Z`. It runs on the signing machine, from its checkout of the code
repository.

**The release order** (BR-534; the owner, 05.12: the emulator tests «обязательно перед релизом») — one commit from
step 1 to step 4:
1. raise `PLATURUM_VERSION` (`electrum/version.py`) and commit it on `platurum`, if not done;
2. the emulator smoke of THAT commit, in the background (several sessions, one after another; their minutes:
   `contrib/platurum/emulator` README): `make -C contrib/platurum/emulator smoke REF=<commit>` — all its scenarios, no
   `ONLY=`, from a checkout without uncommitted changes in `contrib/platurum/emulator`;
3. tag that same commit `vX.Y.Z`;
4. `make -C contrib/platurum/release release TAG=vX.Y.Z`.

Any commit made after the smoke, the version's too, is another commit: its own smoke is owed before it is tagged.

Step 4 refuses — after the checks of the options, the tag, its branch and its version; before the release notes, the
versionCodes, the codes log, the release root, the key files, the token and any build — unless the main checkout's
evidence (`.apk-build/emulator-runs/`) holds a smoke of the tag's commit — ONE run, every session of it
(`<run>/part-<k>/verdict.json`; a run of before BR-553 is one session, `<run>/verdict.json`) — that is green, `exit` 0, `ref`
its FULL sha, every scenario of the harness AT THAT COMMIT green (`contrib/platurum/emulator/scenarios/s<n>.py`; a smoke
narrowed by `ONLY=` is not one), run by a committed harness (its `harness.commit` does not end in `-dirty`: the files that ran
were those of no commit; a clean checkout of another commit is fine), and accepted by the harness's own validation (`make -C contrib/platurum/emulator verdict`). It is judged by
`emu.py smoke-gate` (this checkout's). The refusal names the commit and the command of step 2, and one line per run of
that commit it did not accept, with why (a prove, a red or error result, the scenarios not run, a session missing,
interrupted or of another run, a harness of no commit, the validation's problems); sessions of different runs never make
one smoke; a run it accepts is named on the terminal, and under it every scenario that was red once and green on its second
try, with the first red message (`retried: …`, BR-724): it refuses nothing, read it before you go on.
No flag skips it; a rehearsal (`--arch x86_64`, `--module softhsm`, its own `--codes-log`) is judged as a release, and
so is `release-finish` (it spends the APK's code and places a release); `release-export` is not (it builds, signs and
logs nothing; the finish that follows is judged).

**What it needs.** A tag `vMAJOR.MINOR.PATCH` of that repository, on the local branch `platurum`, whose commit carries
`PLATURUM_VERSION = 'MAJOR.MINOR.PATCH'` (`electrum/version.py`; raised and committed before the smoke, The release
order, the next PATCH after any release); the builder image (`contrib/platurum/build-release-apk.sh`; a first release build without a cache takes
hours, `SEED_CACHE=<a .buildozer_qml of the test builds>` copies one); `KEY_DIR` (default
`~/.local/share/platurum-release`) with `developer.cert-sha256` and its image pin, and for the token (the default)
`developer.token-pin` and the token image pinned (The token, steps 2, 6–8) — the command asks you to insert the token
when the build is done, so it needs a terminal; for the `.p12` from KeePass, `SIGN_WITH=keystore` and
`KEY_DIR=<a 0700 directory with developer.p12, developer.cert.pem and developer.cert-sha256>` (the password is typed
when there is no `developer.password`; pin the signing image for that directory first, The image pin). Always, in the
same `KEY_DIR`: the Play upload key — `upload.p12`, `upload.cert-sha256` and its image pin `upload.image-id`
(`make pin KEY_NAME=upload …`, The image pin), and `upload.password` or a terminal to type it (`SIGN=aab`: the file
only). A release that signs an AAB (`SIGN=both`, the default, and `SIGN=aab`) does not run without the upload key;
`SIGN=apk` does not need it. The first AAB build on a machine builds the bundletool
image once (`contrib/platurum/Dockerfile.bundletool`: the pinned builder image plus bundletool 1.18.1, its jar fetched
from the GitHub release of google/bundletool and checked by its sha256) — the one network step besides the build's own.

**Before the tag: Python or a native recipe changed** (BR-405, audit A-17). When the release changes the Python version
(`contrib/android/p4a_recipes/python3/`, `hostpython3/`), any native recipe of `contrib/android/p4a_recipes/`, the
`requirements` of `contrib/android/buildozer_qml.spec` or the python-for-android commit of `contrib/android/Dockerfile`,
check on a device the scenario "the app updated from Google Play and NOT launched". The channel watch job
(`ChannelWatchJobService`, in the app's main process) then starts the Python process `:channelwatch`
(`ChannelWatchService`) with the Python files the previous version unpacked and the new APK's native libraries; nothing
checks it until the app is opened. The rule applies when this prints anything:

`git diff --stat v<previous>..HEAD -- contrib/android/p4a_recipes/ contrib/android/Dockerfile contrib/android/buildozer_qml.spec`

The check runs on TEST builds: only their Python logs at INFO (a release build logs warnings only, where a clean end
and a crash at start look the same), and both test builds are `app.platurum.test.electrum` signed with the debug key of
the build area, so one installs over the other:
1. build both (each prints `apk: <file>` at the end):
   `contrib/platurum/build-test-apk.sh arm64-v8a --ref v<previous>`
   `contrib/platurum/build-test-apk.sh arm64-v8a --ref HEAD`
2. on a phone, install the first and open it, with a wallet that has a channel (the job is scheduled only while
   there is one): `adb install <the v<previous> test APK>`
3. install the second over it WITHOUT opening it: `adb install -r <the HEAD test APK>`
4. force the job: `adb shell cmd jobscheduler run -f app.platurum.test.electrum 7615`
5. `adb logcat` must show, from the `:channelwatch` process, `channels checked:` and then `done:`; a traceback,
   `Fatal signal`, `UnsatisfiedLinkError` or `dlopen failed` there instead is the failure.

On a release build (`app.platurum.wallet`, e.g. an update from the internal testing track) only the absence of a
traceback, `Fatal signal`, `UnsatisfiedLinkError` and `dlopen failed` in the `:channelwatch` process can be read. A
release that does not touch these files needs no such check.

**What it does**, stopping at the first failure: checks everything that can be checked before a build (the tag, the
branch, the version, the emulator smoke of the tag's commit (The release order), both versionCodes — the APK's and the AAB's — against every code already released, the release
root and directory, the key files, the terminal) → builds the release-unsigned APK of the tag's commit for phones
(`arm64-v8a`; the tag is resolved once, the build gets the commit), then the release-unsigned AAB for Google Play
(`build-release-apk.sh arm64-v8a --aab`: the same app without the permission `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`,
BR-27; arm64-v8a only) → checks what was built (commit, package, version, versionCode, sha256 of each; the AAB's
permissions are the APK's without that one) → signs the APK (`release-key.sh sign --token`, or `sign --keystore …
--name developer`) → verifies it → signs the AAB with the upload key FILE (`sign --keystore KEY_DIR/upload.p12 --name
upload`; the token is never used for it) → verifies it against `upload.cert-sha256`, and that it is the verified unsigned
AAB plus its signature → writes the files → logs both versionCodes → places the directory. On the terminal: the builds'
output (printable characters only), the signing tools' lines, and at the end the directory and its `SHA256SUMS`.

**What it writes**: `~/platurum-releases/Platurum-<version>/` (`RELEASE_ROOT=` for another root outside any git tree
and Syncthing folder): `Platurum-<version>-arm64-v8a.apk` (signed, for the website), `Platurum-<version>.aab` (signed
with the upload key, for Google Play), `SHA256SUMS` (both; `sha256sum -c SHA256SUMS`), `developer-cert-sha256.txt` (what
the website prints, "The fingerprint on the website") and `manifest.txt` (one `key: value` per line: tag, commit,
versionName, versionCode (the APK's), abi, package, apk, apk-sha256, unsigned-apk-sha256, unsigned-build, signed-with,
developer-cert-sha256, rehearsal, aab, aab-sha256, aab-versionCode (read from the AAB by bundletool), unsigned-aab-sha256,
unsigned-aab-build, upload-cert-sha256, date). The unsigned builds stay in the build area (`.apk-build/release/out/`).

**The codes log** `released-codes.txt` next to this file: the run appends two lines (versionCode, kind `apk` and `aab`,
abi, version, tag, commit, date, certificate) — one for `SIGN=aab` (the AAB's), `SIGN=apk` and `release-finish` (the
APK's) — commit them right away. Both lines carry the developer certificate:
Google Play signs what it delivers with the developer key (PEPK, "Google Play"). The codes: the website's APK
`((MAJOR·100+MINOR)·100+PATCH)·10+3`, the AAB the same with 0 (`contrib/android/get_apk_versioncode.py`): 0.1.0 gives
1003 and 1000, 0.1.1 gives 1013 and 1010. Within a version the AAB is below the APK, so Play never moves a website user
sideways to the same version; every next version's AAB is above every code of the version before. A new code, over the
codes on that log, on the log at the tip of `platurum` and in the manifests of the release root (`versionCode`, the
APK's, and `aab-versionCode`, the AAB's, of `Platurum-<version>`, `-aab` and `-apk`), must be (a) above every code of
its own kind, (b) not a code of the other kind, and (c) of a version not below the version of any released code — in
that order, each refusal naming its rule. So the two codes of one version are released in either order (1.0.2's AAB
100020 after its APK 100023, and back), a re-run is refused by (a), and a part of an older version after a newer one by
(a) or (c); one package, one app-signing key. A code
once logged is burnt, also when nothing was uploaded: a broken release is fixed by the next PATCH. A version has either
one directory, `Platurum-<version>` (both files), or up to two, its parts `Platurum-<version>-aab` and
`Platurum-<version>-apk` (the code rule refuses a part beside the whole, and a part twice): a second ABI of a
released version is not possible. The log's lines must all carry the certificate of the key that signs; a run with
another key is refused.

**Never overwritten**: an existing directory of the run's kind (`Platurum-<version>`, `-aab` or `-apk`, or a symlink
there) refuses the run before the build; so does a released code. Re-running a released tag is therefore always refused.

**A release in parts** (BR-366: Google Play from the phone, the website when the owner is at a computer with a token).
`SIGN=both` (the default) is everything above. Every mode builds both files and compares their permissions (BR-27).
- `make … release TAG=vX.Y.Z SIGN=aab` — Google Play only: no token, no PIN, no terminal, no prompt. It needs
  `upload.p12`, `upload.cert-sha256`, its pin and `upload.password` (`make password-file`; without it the run is refused
  before the build, never a prompt) and `developer.cert-sha256` (its line in the codes log). It writes
  `Platurum-<version>-aab/` (the AAB, `SHA256SUMS`, `manifest.txt` beginning with `kind: aab`: no APK line), logs the
  AAB's code only, and keeps OUR unsigned APK with its build record in `<root>/.pending/Platurum-<version>-apk/`
  (`pending.txt`: `kind: pending-apk`, tag, commit, versionName, versionCode, abi, package, unsigned-apk-sha256,
  unsigned-build, developer-cert-sha256, rehearsal, date) — not when the APK's code can no longer be released (a note).
- `make … release TAG=vX.Y.Z SIGN=apk` — the website only, signed here (the token, or `SIGN_WITH=keystore`): writes
  `Platurum-<version>-apk/` (the APK, `SHA256SUMS`, `developer-cert-sha256.txt`, `manifest.txt` beginning with
  `kind: apk`: no AAB line) and logs the APK's code only.
- `make … release-export TAG=vX.Y.Z EXPORT=/abs/folder` — the kept APK (its sha256 checked against `pending.txt` and its
  build record) and its `.sha256` into the folder (a Syncthing folder is fine; a git work tree is refused; nothing is
  overwritten); refused when its code can no longer be released, so the token is not touched for nothing. Nothing is
  logged.
- `make … release-finish TAG=vX.Y.Z SIGNED=/abs/signed.apk` — the laptop's file (The token, "Signing the website APK on
  another computer"): not a symbolic link, a regular file outside `KEY_DIR`, at most the kept APK plus 1 MiB; copied
  into a 0700 staging of the root (a link put in its place meanwhile is copied as a link and refused), proven byte for
  byte against the kept build of the tag's commit (`apk-entries.py`: everything before the
  central directory equal, then zero padding to 4096, one signing block holding only v2, v3 and padding, its one signer
  in each scheme the developer certificate, no key-rotation attribute, no byte beside the signer's parts, the central
  directory equal, the end record equal but for its offset), verified (the signatures themselves:
  `release-key.sh verify`), logged (the APK's code is spent HERE, not at the export) and placed as
  `Platurum-<version>-apk/` (`signed-with: elsewhere (release-finish)`); the kept APK is then removed.
- export and finish take the root's lock at once or refuse: "a release run holds … (a build is running); nothing was
  changed — run the same command again when it has ended".
- A successful `SIGN=apk` or finish names every kept APK that can no longer be finished (delete it by hand); nothing
  else deletes one.
The website reads `Platurum-<version>/` or `Platurum-<version>-apk/`; `Platurum-<version>-aab/` and `.pending/` are not
for it.

**Google Play by API** (BR-252): `make -C contrib/platurum/release play-upload TAG=vX.Y.Z` sends
`Platurum-<version>-aab/` (`SIGN=aab` above) and the tag's release notes to Google Play's **internal testing** track
through the Google Play Developer API, without a browser (`play-upload.py`). Production is never sent: promoting the
release is your tap in the Play Console app. Google accepts API changes only for an app that already has a build
uploaded by hand (1.0.1 was), so this is for 1.0.2 and later.

Your one-time steps (on a phone or a computer):
1. Google Cloud console → your project (or a new one, e.g. "Platurum release") → APIs & Services → Library → enable
   **Google Play Android Developer API** (without it every call answers 403).
2. IAM & Admin → Service accounts → Create service account (a name such as `platurum-upload`; no project role).
3. The account → Keys → Add key → Create new key → JSON: a file downloads. If Google refuses to create keys (the
   organisation policy `iam.disableServiceAccountKeyCreation`), stop and say so: the policy has to be lifted first.
4. Play Console → Users and permissions → Invite new users → the account's e-mail address
   (`…@….iam.gserviceaccount.com`) → App permissions → Platurum only → **Release apps to testing tracks** and nothing
   else → Invite.
5. Bring the JSON file to the release computer (Syncthing is fine for the trip) and put it next to the release keys:
   `install -m 600 <the downloaded file> ~/.local/share/platurum-release/play-service-account.json`
   (another `KEY_DIR=`: that directory). It never goes into git.
6. Delete the downloaded file everywhere else: the phone's Downloads, the Syncthing folder. Syncthing keeps deleted
   and replaced files in the folder's `.stversions` when file versioning is on: empty that folder's `.stversions` on
   both sides (the phone and this computer). Make sure the folder is shared with no other device (Syncthing → the
   folder → Sharing): every device it is shared with got its own copy of the key. A leaked key can upload to
   the testing tracks — and, while the account also holds the store-listing permission (`make play-listings` below),
   change the public store listing of the app: delete it in the Cloud console (the account → Keys) and make a new one.

Each release: `make … release TAG=vX.Y.Z SIGN=aab`, then `make … play-upload TAG=vX.Y.Z` (`RELEASE_ROOT=` as for
the release). It prints the package, the track, the versionName and versionCode, the languages whose notes are sent and
those skipped, and asks `[y/N]` before the commit; `CONFIRM=<the versionCode>` commits without asking (a run started
from the phone; a wrong number is refused, and an exported `CONFIRM` is ignored). Without a terminal and without
`CONFIRM` it refuses before anything is sent.

What it checks before anything is sent: the tag and that its commit is the release's; the manifest (`kind: aab`, the
package, the version, `rehearsal: no`); that this release was not uploaded before (`play-upload.txt` in its directory,
written after the commit); the codes log (this AAB's line is on it, and no AAB code above it); the key file (a regular
file of your uid, mode 0600 or 0400, not a link, outside any git work tree and Syncthing folder, a service-account JSON
whose `token_uri` is Google's); the tag's release notes by that commit's own `check.py --release`, and every notes
language in the table of Play languages in `play-upload.py` (`eo_UY` has no Play language: skipped and named; a new
catalogue without a row is refused); a private copy of the AAB whose sha256 is the manifest's and `SHA256SUMS`'; a
local docker daemon (a unix socket: the key goes to the docker CLI's standard input); the key image (`make image`).

Then one container per API call, each with its own short-lived token, in this order: make an edit → read the store
listing languages (notes go only to languages that have a listing; the rest are named as skipped) → read the internal
track (refused if it already holds this versionCode or a higher one) → upload the bundle (Play must read this
versionCode and this sha256) → set the internal track to this release, `completed`, with its notes (Play's answer must
be what was sent) → the summary, the edit's expiry and the question → commit, or delete the edit. Any refusal after the
edit was made and before the commit deletes it; nothing is published until the commit. The commit replaces what the
internal track held. A failure once the commit has started (an error answer, no answer, a timeout, Ctrl-C) leaves its
outcome unknown: the run says so, deletes nothing, and you look at the internal testing track in Play Console (a new
run is refused while that track holds this versionCode). An option given with an empty value (`--stub ""`,
`--key-dir ""`, …) is refused like a missing one.

What leaves the computer: the AAB, the notes and a token made from the key. The containers run the key image by its ID
(curl, openssl), read-only, without capabilities, home directory or core dumps, with the network. Each gets only the
private key on standard input (taken out of the JSON; the JSON itself is never mounted), its request (the JWT to sign,
the request's body) read-only, a directory for the reply, and the upload also the private AAB copy read-only. The key,
the JWT and the token stay in the container's memory (`/tmp`) and never appear in any command line, output or log;
Google's error texts are printed as printable ASCII, at most 400 characters. `upload.p12`, `upload.password`, the PIN,
the token and the developer key are never read.

Not proven here, only by your first real run (the selftest runs against a stub): Google's exact addresses, request
bodies and answers, the Play language codes, that «Release apps to testing tracks» is enough for an internal commit,
that a commit is not refused for other pending changes in Play Console, the edit's expiry, and whether a deleted edit
leaves its versionCode free.

**The store listing in every language by API** (BR-365): `make -C contrib/platurum/release play-listings` creates, in one
edit, the Google Play store listing (title, short and full description) of every language of
`contrib/platurum/play-listing` (its README; the texts of the repository's HEAD, never uncommitted ones) that Play does
not list yet. A language Play already lists — en-US, which you typed in Play Console, and any other — is never written:
the run prints whether its title, short and full description differ from the files, and you change it in Play Console
if you want. Graphics and screenshots are not sent: a new language shows the default language's (if Play refuses a
language without graphics of its own, the run prints Google's text and stops, nothing published).

Your one-time step before the first run: Play Console → Users and permissions → the service account → App permissions
→ Platurum → add the store-listing permission (**"Manage store presence"** — the name is not verified here; a 403 answer
to the first PUT of a run prints a line naming this step; a 403 at validate or at the commit prints Google's text only)
→ Apply. The notes upload above does not need it: remove it again after the run, so a leaked
key cannot change the public listing. `make play-images` (below) needs the same permission again: add it before that
run and remove it after.

The run: `make … play-listings` prints HEAD's commit, the languages Play lists now, for each of ours that Play lists
`title/short/full same|differs`, the languages Play lists that have no texts here (untouched), a WARNING when a
language to be created has the same base language as one Play lists under another code (e.g. our `no-NO` beside Play's
`nb-NO`: if Play means one language by both, answer n), the languages to create, Google's validation, the review line,
the edit's expiry, and asks `[y/N]`; `CONFIRM=<the number of languages to create>` commits without asking (a wrong
number is refused). Only `y` or `yes` commits: Enter, any other answer or the end of input leaves it uncommitted and the
edit deleted. Without a terminal and without `CONFIRM` the run is refused before anything is sent. Checked before anything is sent: no uncommitted change under `contrib/platurum/play-listing`, HEAD's
own `check.py` passes, HEAD's table of Play languages is the running script's, the key file as for `play-upload`, docker.
Then: an edit → the listings Play has (it must be a list with en-US) → one PUT per language to create, nothing else →
the listings again (exactly the earlier ones, unchanged, and the new ones as sent) → Google's validate → the question →
commit. Any refusal before the commit deletes the edit; a failure once the commit has started leaves its outcome unknown
(look at the store listing's languages in Play Console). Nothing is written on this computer: Play's list is the record,
and a second run creates only what is still missing ("nothing to send" when nothing is). Never run `play-listings`
and `play-upload` at the same time: each makes its own edit, and what Google does with two open edits of one app is not
known here — run one, let it finish, then the other.

Review. By default the commit goes without `changesNotSentForReview`: Google decides whether the new listings go to
review at once (while 1.0.2 is in review, how Google combines the two is not known here). The conservative choice is
`make … play-listings NOT_SENT_FOR_REVIEW=1` (only the value 1; any other is refused): the listings are committed but held
until you tap "Send for review" in Play Console → Publishing overview — e.g. once 1.0.2 is through. The trap between
the two: after a `NOT_SENT_FOR_REVIEW=1` commit, send those changes for review BEFORE the next `make play-upload`, whose
commit may otherwise be refused ("changes cannot be sent for review automatically" — reported as an outcome unknown);
if a commit without the flag is refused with that text, run again with `NOT_SENT_FOR_REVIEW=1` (safe: the second run
creates only what is missing). And the reverse: a commit WITH `NOT_SENT_FOR_REVIEW=1` may be refused because the app's
changes are sent for review automatically (Google's text names `changesNotSentForReview`): then run again without it.
All of these Google behaviours are hypotheses until your run. `NOT_SENT_FOR_REVIEW=` given to `make play-upload` is
refused: it is an option of the store listings only.

After the listings exist, `make … play-upload TAG=v1.0.3` sends the notes to every listed language (it always sent to
the languages Play lists; until now that was en-US only).

Not proven here (the selftest runs against a stub): the permission's name and that it suffices, Google's spelling of
the language codes (the run prints them before the question), that Google stores and echoes the texts unchanged (a
mismatch is refused, naming the field and the first differing position), whether a language without its own graphics
is accepted, and what a commit does while another change is in review.

**The phone screenshots in every language by API** (BR-474): `make -C contrib/platurum/release play-images
SHOTS=/absolute/dir` makes, in one edit, the Google Play PHONE screenshots of every language of `SHOTS` exactly its 7
frames, in order. `SHOTS` holds one directory per store-listing catalogue, named as `contrib/platurum/play-listing/<cat>/`
(`en` is en-US; the code comes from the same table as the listings), each with exactly 7 files `0[1-7]-<scene>.png`, the
same 7 names in every catalogue — the layout of the brand repository's `brand/play/shots/`. Its `tablet7/` and `tablet10/`
are never opened, and a top-level name that is not a catalogue (`sheet/`) is printed and not read. What is never
written: the 7-inch and 10-inch screenshots, the feature graphic, the icon, any other image type, and every language Play
lists that `SHOTS` lacks. A language whose phone screenshots in Play are already these 7 in order (by the sha256 Play
reports) is not touched, so a second run after a success changes nothing ("nothing to change").

Checked before anything is sent: every frame is copied into the private directory and the copy checked — a PNG (every
chunk's CRC, nothing after its end), 8-bit RGB without transparency ("24-bit PNG (no alpha)"), each side 320 to 3840 px,
the long side at most 2.3 times the short one, at most 8 000 000 bytes (Google's limits for phone screenshots, Play
Console Help "Add preview assets", read 08.12.2026), no two equal frames in a language; then the key file and docker as
for `play-upload`. What is uploaded is the checked copy, even if the frames are rewritten during the run. Then: an edit →
the listings (a language of `SHOTS` without a store listing in Play is refused, nothing written: run `play-listings`
first) → the phone screenshots of every `SHOTS` language → per language to replace: delete its phone screenshots, upload
our 7 in order (each echo must carry our sha256), and for en-US its tablet screenshots read before and after, required
unchanged (each image's id and sha256, in order; not its preview url) → every `SHOTS` language read back (exactly our
7, in order) → Google's validate → the summary: per language "replaced" (with what Play had) or "already our 7,
untouched", the listed languages not in `SHOTS`, one digest of every code, position and sha256, the review line, the
edit's expiry → `[y/N]`, or `CONFIRM=<the number of languages to replace>` (a wrong number is refused before anything
is written). Any refusal before the commit deletes the edit; a
failure once the commit has started leaves its outcome unknown — run again: it replaces only what still differs.

`DRY_RUN=1` runs all of it up to Google's validate and the summary, then deletes the edit: the way to see what would
change, and to prove on the real Play what the selftest cannot (below). Compare its digest line with the committing run's:
equal digests mean the same frames. `DRY_RUN=` counts only on the command line (one exported in the shell stops make), only
the value `1`, never with `CONFIRM`; `SHOTS=` or `DRY_RUN=` given to `play-upload` or `play-listings` is refused (they
have no dry run). `NOT_SENT_FOR_REVIEW=1` works as for the listings. When en-US is replaced, the summary says so: every
listed language without phone screenshots of its own shows en-US's, so a `SHOTS` without some language changes what that
language shows too. Never run `play-images` beside `play-listings` or `play-upload`.

Not proven here (the selftest runs against a stub): that Play's `sha256` is the hex sha256 of the uploaded file's bytes,
and that its list comes back in upload order (the first `DRY_RUN=1` shows both as Play answers inside its edit: if either
is false, the run refuses at the first upload or at the read-back, nothing committed); that Play keeps the same after
the commit (a dry run cannot show it: right after the commit, run `DRY_RUN=1` again and expect "nothing to change" — a
language it lists to replace again means Play's committed hashes or order differ from what the edit showed, and every
later run would replace it again: stop and look before committing again); that Play shows the screenshots in that
order (no endpoint reports it — look at one replaced language in Play Console after the commit); Google's limits beyond
the ones checked; whether Google throttles about 300 token requests in one run.

**Exit 3 — the token refused the PIN.** The line "one try was used; nothing is retried": look at `make -C contrib/platurum/release token-piv-info`
(tries left), remove `KEY_DIR/developer.token-pin` and write it anew (`make token-pin-file`), then run the command again.
Under make the exit code shows as make's "Error 3" and exit 2: look for the line, not the code. Until the PIN file is
written anew, the next run with the same file is refused before the build (the root's `.pin-refused`, mode 0600, holds
that file's device, inode, time and size, never its content); another `RELEASE_ROOT`, or `make token-sign` directly,
does not see that guard. When the marker cannot be written, the line says so instead ("the next run with the same PIN
file is NOT refused").

**Interrupted runs.** Ctrl-C during the build stops this command, not the build: `build-release-apk.sh` runs `build.sh`
in a session of its own, whose container keeps running — `docker ps`, then `docker stop` that container. Until it is
gone (`docker rm electrum-android-builder-cont-platurum` if it stays as exited), every next build refuses to start: a
build container must never write the clone while the next build prepares it. Each build gives its clone a fresh `.git`
(cloned from the repository, the old one removed), cleans the work tree and checks the commit out whole, so nothing the
networked build container wrote is run here; the submodules are fetched again by the next build. That clone
(`src/` of the build area, by default `.apk-build/release/src` of the main checkout) is only ever one the build made:
the file `src.release-clone` next to it holds the clone's resolved path, written when a build makes the clone (or takes
an empty directory there), and no container mounts the directory it is in. An existing `src` without that file naming
it — another repository, a data directory, a mistyped `PLATURUM_RELEASE_BUILD_DIR` — is refused before anything is
removed ("exists and is not a release clone made by this script"); so is an unreadable one. A release clone made before
this file existed is marked once by hand; when `src` looks like one (it has `.buildozer_qml/` and
`contrib/android/build.sh`) the refusal names the command — otherwise it names none: check `PLATURUM_RELEASE_BUILD_DIR`
— for the default area from the top of the main checkout:
`C=$(realpath .apk-build/release/src) && printf '%s\n' "$C" > "$C.release-clone"`. A run killed hard leaves `Platurum-<version>`'s staging `.Platurum-<version>.partial.XXXXXX` in the root; the
next run names it and never reuses it. When the staging holds the release of a line already on the codes log (the run
was killed after logging the code), the note says "holds the release logged as versionCode N": it is a whole release —
move it to `Platurum-<version>` by hand. Any other staging (the note says "delete it by hand") is deleted by hand. If
the run stops after the code was logged (the last step, placing the directory, failed), the staging is kept and named:
move it to `Platurum-<version>` by hand. A signal that arrives while the code is being appended is ignored for that
moment, so the staging of a logged code is never removed.

**A rehearsal** (an invented key, the emulator) writes only its own files: it needs its own
`--codes-log` (an existing file; `: > "$R/codes"` makes an empty one; not inside a git work tree or a Syncthing folder,
not the repository's log under another name), `--out-root` (not `~/platurum-releases`, inside it or around it) and
`--key-dir` (not the default `~/.local/share/platurum-release`). It reads the repository's codes log (a key whose
certificate is on it may not rehearse) and never writes it. Only the DEFAULT root and key directory are known to the
command: another real root (`RELEASE_ROOT=`) is refused to a rehearsal once it holds a real release (a root holds
rehearsals or real releases, never both, and a rehearsal's manifest says `rehearsal: yes`), and another copy of the
released key (the KeePass `.p12`) once its certificate is on the repository's log. Any run refuses a codes log that is a
key file (inside the key directory, one of its files by another name, or named `*.token-pin`, `*.password`, `*.p12`)
before reading it, and names a malformed log line by its number, never printing it. `--module softhsm` and
`--arch x86_64` (both the APK and the AAB for the emulator) are rehearsals by themselves. `--seed-cache` (`SEED_CACHE=`)
is refused when it is the key directory, the default one or any key file of either (resolved; also one the run does
not use, a `developer.p12` next to a token run, or the default directory's in a rehearsal), inside one or around one:
it is copied into the build, and
the builder gets the resolved path. Key files inside a git work tree or a Syncthing folder are refused before the build.

A rehearsal builds the tag exactly as the real run does — hours without a build cache (give `--seed-cache`), and the
build reaches the network (PyPI, GitHub) for what the image and the cache do not hold. It needs a tag: rehearse on the
release tag after creating it and before the real run, or in a throwaway clone of the repository with a test tag (a
`vX.Y.Z` tag made in the real repository only to test is still a release tag there). With the SoftHSM store of the
rehearsal above (its steps 1–6), first an invented upload key in the same directory and its pin (the same image as the
invented developer key): `make -C contrib/platurum/release upload-key KEY_DIR="$R/keys"` and
`make -C contrib/platurum/release pin KEY_DIR="$R/keys" KEY_NAME=upload SIGN_IMAGE="$TID" REVIEWED_ID="$TID"`, then:
`mkdir -m 755 "$R/out"; : > "$R/codes"; bash contrib/platurum/release/release-tag.sh vX.Y.Z --key-dir "$R/keys" --module softhsm --softhsm-dir "$R/hsm" --codes-log "$R/codes" --out-root "$R/out"`.

## Backups — two, off the machine

Lost key = no update ever again for anyone who installed the APK from the website or from F-Droid with the developer
signature. Keep two copies of `NAME.p12`, `NAME.cert-sha256` and `NAME.cert.pem` off this computer on two different
media (for example two USB sticks in two places), and the password separately (a password manager and paper). Not
in a Syncthing folder or any other synced folder (`create` refuses Syncthing for the live copy for the same reason),
and not in a home-directory backup that nobody decided on (`~/.local/share/platurum-release` included, step 5).

After making a backup, check it: in a shell with `umask 077`, copy `NAME.p12`, `NAME.cert.pem` and `NAME.cert-sha256`
from the backup medium into a fresh 0700 directory on this machine (a FAT or exFAT stick cannot hold the 0600 mode and
this uid's ownership that `check` and `sign` demand), with no password file, run
`make -C contrib/platurum/release verify KEY_DIR=<that directory>`, paste or type the password when it asks, and
delete the directory. On the signing machine the same copy can also `sign --password-tty` a copy of any APK after a
`pin`.

## The fingerprint on the website

The download page publishes, next to each APK and its file SHA-256, the developer certificate's SHA-256
(`developer.cert-sha256`). A user can check an APK with `apksigner verify --print-certs Platurum.apk` (line
`Signer #1 certificate SHA-256 digest`) or with an app such as AppVerifier; Android itself refuses an update signed
by another key.

## Google Play

Play App Signing with our own key, and a separate upload key, as Play recommends:
1. In Play Console, at the first release: App integrity → App signing → choose to use your own key, "Export and upload
   a key from Java keystore". The page gives the PEPK tool (`pepk.jar`) and Google's encryption public key; the
   maintainer downloads them from that page.
2. Run PEPK on this machine, offline, with the developer keystore: `make -C contrib/platurum/release pepk
   PEPK_JAR=/abs/pepk.jar ENC_KEY=/abs/encryption_public_key.pem OUT=/abs/developer-pepk.zip` (KEY_DIR's
   `developer.p12`; `KEY_NAME=` for another). PEPK is foreign code holding the open key, so it runs in the key image (by
   its digest, never pulled), `--network none`, no home directory, mounts only the keystore, the jar and the encryption
   key read-only and a fresh directory next to OUT; it asks for the passwords on the terminal (`java -jar /w/pepk.jar
   --keystore=/k/key.p12 --alias=developer --output=… --include-cert --rsa-aes-encryption
   --encryption-key-path=/w/encryption_public_key.pem`). The jar's SHA-256 is printed first; OUT is placed 0600 and
   never over an existing file, outside any git work tree and Syncthing folder. Upload the zip, then delete it.
3. Create the upload key (`create --name upload`), upload `upload.cert.pem` in the same page, and sign every AAB with
   it (`sign … .aab`). A lost or leaked upload key can be reset through Play support; the app-signing key cannot.
4. Unattended Play releases: `make -C contrib/platurum/release password-file` once (Where the key and the password
   live), then `make -C contrib/platurum/release release TAG=vX.Y.Z SIGN=aab` for each version (The release command).
5. Upload by API, from 1.0.2 on: `make -C contrib/platurum/release play-upload TAG=vX.Y.Z` (The release command,
   "Google Play by API": your one-time steps, the service-account key, the internal testing track only).

## F-Droid

F-Droid builds the app itself. It ships the developer's signature only for a reproducible build: its build must be
byte-identical to ours except the signature, then it copies our signature onto its build (apksigcopier; this is why
signing keeps the zip layout). Otherwise F-Droid signs with its own key, and F-Droid builds and website/Play builds do
not update each other (a user must uninstall to switch).

## Loss and leak

- **Leak of the developer key:** rotate with APK Signature Scheme v3: `apksigner rotate --out lineage --old-signer
  --ks old.p12 --new-signer --ks new.p12`, then sign by hand with `apksigner sign --ks old.p12 --next-signer --ks
  new.p12 --lineage lineage --alignment-preserved true …` (this script does not do rotation). Android 9+ (API 28)
  accepts the new key as a successor; Android 8.x (API 26–27) still checks the old one (the v2 signature). In Play:
  App signing → "Request key upgrade". Publish the new fingerprint and the reason on the website.
- **Loss of the developer key:** no rotation is possible without the old key. Play keeps working if Google holds the
  app-signing key (PEPK above); website and F-Droid users must uninstall and reinstall (after saving their 12 words).
- **Loss or leak of the upload key:** Play support resets it; nothing changes for users.

## Core dumps

The script sets the core size limit to 0 on the host and in every container, and every JVM runs with
`-XX:-CreateCoredumpOnCrash`. The limit stops a core only where the kernel writes cores as files. When
`kernel.core_pattern` pipes cores to a handler (`|/usr/lib/systemd/systemd-coredump …` on systemd hosts), the kernel
does not apply the limit, and the handler decides: systemd-coredump stores the core of a crashing process (also one
in a container) under `/var/lib/systemd/coredump/`, readable by that uid and root, and copies its environment into
the journal, where the members of the groups `adm` and `systemd-journal` can read it too (apport, Ubuntu's handler,
writes under `/var/crash/`). A crash, or a signal such as SIGABRT sent by any process of this uid, would then store
the memory of the script or of a container process, password included. On such a host set `Storage=none` in
`/etc/systemd/coredump.conf` (a root step), or accept the risk under option A, where this uid can read the password
file anyway. When the password is typed (`create --password tty`, `sign --password-tty`, `check` of a key without a
password file, `token-pin-file`), and before the ykman container of `token-import` (ykman asks for the keystore
password and the PIN, only the PIN when it adds the certificate), `token-change-pin`, `token-change-puk`,
`token-change-management-key`, `token-unblock-pin`, `token-slot-clear` and `token-piv-reset`, on a host whose
`kernel.core_pattern` starts with `|`, the script prints one
`release-key: WARNING: kernel.core_pattern pipes core dumps to a handler …` line before the prompt. `selftest` prints
which case the host is.

## Half-runs

- `create` killed with SIGKILL leaves `DIR/.create.XXXXXX` (0700); it may hold the generated password and an
  unfinished keystore. No final file is placed in that case. Delete the directory by hand once no `create` runs.
  Any other failure or a normal signal removes it.
- `sign` killed with SIGKILL may leave `OUTDIR/.sign.XXXXXX` with an unverified signed copy (no secret). Delete it.
- `password-file` killed with SIGKILL may leave `KEY_DIR/.password.XXXXXX` holding the typed password (0600). Delete it.
- `pepk` killed with SIGKILL may leave `.pepk.XXXXXX` next to OUT with PEPK's output (the key, encrypted for Google).
  Delete it.
- The release command: a staging is `.Platurum-<version>[-aab|-apk].partial.XXXXXX` (its note names the folder of its
  kind), a kept APK's `.pending/.Platurum-<version>-apk.partial.XXXXXX` (never a release: delete it), an export's
  `.Platurum-<version>-<abi>-unsigned.apk.XXXXXX` in the export folder (delete it).

## Decisions for the maintainer

Before the real key is created:
- which `KEY_DIR`, and which password mode (options A, B, C above);
- whether an encrypted copy of `NAME.p12` should live anywhere else (the keystore is encrypted by its password; the
  code repository is excluded: the build container mounts it, and `.gitignore` here ignores `*.p12 *.pfx *.jks
  *.keystore *.password`; never copy the password next to it);
- which backup media and places (two, off the machine);
- on a systemd host, whether to set `Storage=none` for core dumps (above);
- before the first Play release: check that PEPK reads a PKCS12 keystore written by JDK 21 (newer PBE defaults); if
  it does not, try the JDK of the image, and do not convert the keystore before deciding how.

## Selftest

`make -C contrib/platurum/release selftest` (it runs `release-key.sh selftest` inside the project's test queue,
`scripts/test-lock`, and then under the machine's heavy-work lock, which the APK builds take too: the selftest reads the
builder image's ID once at start), run from a git work tree of this repository (one cell
checks its `.gitignore`) on a machine with the key image, the builder image, a token image built from that builder
image by the checkout's `Dockerfile.token` (`release-key.sh token-image` for any key pinned to the builder image; the
selftest never builds one and uses no network) and a test APK, creates throwaway keys in
a temporary directory and deletes them at the end (a few minutes). Its default test APK lies in the `.apk-build`
directory next to the clone's main git directory; from another clone give that directory in the environment,
`PLATURUM_BUILD_DIR=/path/to/.apk-build make -C contrib/platurum/release selftest` (the directory that holds the test
APK and its `.txt` from `build-test-apk.sh`). The builder image is `electrum-android-builder-img-platurum:latest`, or the one
`PLATURUM_BUILDER_TAG` names (BR-640: a track with its own builder image runs the selftest on it, after building its token
image from a throwaway key pinned to it); `make pin` without `SIGN_IMAGE` (cell X1) always pins the Makefile's default,
the shared tag's image. Every run gets a temporary HOME, so the real
default `KEY_DIR` is never touched. It signs a copy of a test APK (default: a test build in the build area of
`contrib/platurum/build-test-apk.sh`) and generated AABs, and checks the shape of a key, the make targets (the
default directory, refusals, a second `make key`, variables from the environment ignored), `check` against broken key
directories (a wrong password, another key's fingerprint or certificate, RSA 2048, another DN, a private key of
another certificate), both password modes on a pseudo-terminal, every refusal and failure message, the image pin
(the reviewed ID, the tag per ID on a throwaway image, a re-run), the zip layout, the container flags and images (a
logging shim for every `docker` call, and `docker inspect` of the running containers), and that no throwaway password
appears:
- in the argv or environment of any host process (every run under `strace`);
- in the argv or environment of any container process (sampled from the container's cgroup);
- in the stdout or stderr of any run, its terminal transcript, the shim's argv log, or the docker CLI's stdout and
  stderr (copied by the shim; they carry the containers' output, which the daemon does not log: every container runs
  with `--log-driver none`, a flag the shim checks);
- in any file of the temporary tree except the run's known password files.

The release command (`release-tag.sh`, "The release command") is tested in a throwaway git repository holding
byte-identical copies of the product files and a FAKE `build-release-apk.sh` that speaks the real one's interface (its
argument line, its output tail and its `.txt` with the verification section recorded from a real release build); hook
files make it fail, report another versionCode, log a code, make the release directory or move the tag during the
build. The cells cover every refusal before the build (tag, branch, version, the emulator smoke gate — cells RG: its
judge `emu.py` copied into the throwaway repository with a harness of three scenarios, hand-written verdicts in that
repository's `.apk-build/emulator-runs`, every refused kind alone and together, a real run of each `SIGN` (both, aab,
apk), a rehearsal, finish, export not gated, and the run let through; every other cell finds a green smoke of its commit there — codes log and its form,
rehearsal rules, root, key files), real runs and rehearsals with the keystore and with SoftHSM (the AAB too), the token's prompts on a
pseudo-terminal, a refused PIN and its marker, a failure at every step and what it leaves, faults injected into the
rename and the append of the code, and the `release` target of the Makefile (`make -n` and its refusals; a whole
`make release` is not run). The release in parts (BR-366): `SIGN=aab` without a terminal and without the password file,
`SIGN=apk`, both orders of one version, export into a Syncthing folder and finish of a file signed by the product's
`sign --token` on SoftHSM (as the laptop), and every refusal of finish on a file built to reach exactly that rule (an
entry byte changed and re-signed, a foreign or extra pair in the block, two signers, a v2 signer of another key with a
rotation lineage to the developer key, another certificate, the travelled copy altered, the kept copy altered, broken
signatures of the right certificate (refused by the verify step), the tag moved to another commit, the signed file
turned into a link while it is copied); `apk-entries.py` directly on hand-made blocks (also a v3 signer of another key
or with a rotation attribute, bytes outside the signed data); `password-file` on a pseudo-terminal; `pepk` with a fake
PEPK jar compiled in the builder image (the real PEPK is not run here; its output made a link is refused). The real
builder goes through the same checks only in a real run or a rehearsal. When a cell fails, the runs' stdout, stderr and
terminal transcripts are kept in a directory named at the end (the temporary tree itself is deleted).

`play-upload.py` (BR-252) is tested in a throwaway git repository holding a byte-identical copy of it, the tree's release
notes and empty catalogue files, its own codes log and tags, against a STUB of the API: stdlib Python in the builder
image, started with `--network none`, whose network namespace the product's containers join (`--stub`; the product
refuses a stub with any other network, tested on a container created with the bridge and never started). The key is an
invented RSA key in an invented service-account JSON beside decoy `upload.p12`, `upload.password` and
`developer.token-pin`; its lines, the decoys and the stub's token join the patterns of C4. The stub logs every request
(the bearer only as ok, wrong or missing), keeps every JWT for the host's openssl and the invented public key, answers
by a control file, and holds each request until a reader has read the argv and environment of every process of the
requesting container and grepped the product's live private directory for the token, the key and every signature
(PU5b: a request whose container docker does not list yet is sampled again for up to 2 s; a request where no curl was
seen is one cell, what was found is another). The shim lets a container be made only with `--network none` or the stub's network (any other leaves a canary
and never reaches docker; proven on a copy of the shim), and copies the standard input of play-upload's containers
(each must be the invented key alone). Real mode runs once with a fake `docker` first in PATH and `DOCKER_HOST` at a
missing socket: its six runs' addresses and the C5 flag set with the bridge; each of its six runs is then replayed in
the key image (`--network none`) with a recording `curl`, and every curl call's argv, parsed into options (clusters
such as `-sSk` expanded), must be exactly the expected list (`--proto =https`, no `-k`, `-L` or any other). Other
cells: an empty option value, a docker context with a tcp endpoint, a key directory that is a link into a Syncthing
folder, a token request refused with Google's `invalid_grant`, and a commit that fails (its outcome reported unknown,
nothing deleted). No cell reaches a network.

`play-upload.py --listings` (BR-365) runs from a second throwaway repository built fresh (a byte-identical copy of the
script, the tree's store-listing texts committed) against the same stub, which keeps a live set of listings per cell,
stages PUTs per edit and applies them on commit: the whole run (32 languages created, en-US and ru-RU listed and not
written, fr-CA untouched, each PUT body equal to the files), a second run (nothing to send), the notes upload after it
(34 languages), `--not-sent-for-review` and its refusal in the notes mode, Play's answers that are not what was sent (an
echo, a changed or extended en-US, a dropped, an extra, a re-spelled code), listings without a list or without en-US,
codes spelled otherwise (`EN-us`, `RU-ru`, `nb-NO`), Google's errors at a PUT (403 with the permission hint), the second
read, validate and the commit, the refusals before anything is sent (uncommitted texts, HEAD's check, HEAD's table, a
TAG, `--out-root`, a rehearsal with the default key directory), every request of these runs against the allow-list of
its edit, real mode with a stateful fake docker (the exact URLs), and the make target's forms of `NOT_SENT_FOR_REVIEW`.
Round 1 added: a run without a terminal and without `--confirm` (refused, nothing sent), Enter and the end of input at
the question (not committed), the default key directory typed as `--key-dir` in a rehearsal (refused before the key is
read), a created row whose short or full text or whose other fields come back changed, two catalogues of one Play code,
and the stub now logs and holds every HTTP method, so a PATCH counts against the allow-list.

`play-upload.py --images` (BR-474) runs against the same stub, which now keeps per language and image type a live list of
images and a staged copy per edit (applied on commit, dropped on delete), with PNG frames the selftest makes itself (tiny,
a solid colour per catalogue and scene, written 07 first): a whole run over 33 catalogues and a `sheet/` (en-US with 8
old frames, de-DE with ours reversed, fr-FR with 3 others, fa-IR with hashes in base64, ja-JP empty — replaced; ru-RU
ours with upper-case hashes and the rest ours — untouched; vi in Play and not in `SHOTS` — untouched), each upload's
path, query, type and sha256 against `sha256sum` of the files, the stub's other image types before and after, every
request against the allow-list, the second run (nothing to change); Play's answers that are not ours (an echo, the
read-back reordered, one missing or extra or changed, ru-RU changed under the run, en-US's tablets changed — one added
or one changed in place, a malformed list), what is accepted though it differs in form (hashes in upper-case hex in
every list and echo, a preview url new on every read), Google's errors (403 with the permission hint, 500, validate,
the commit), the dry run, the question (n, Enter, end of input, y), `--confirm` larger and smaller than the languages to
replace, a language without a listing, the files refused before anything is sent and the boundaries accepted, the
option combinations, real mode with a fake docker (the exact URLs; each call's curl options replayed; the container
flags), and the make target.

The token path runs on SoftHSM with invented keys and PINs (8 characters, two of them from `!#%&*+=?@^~`), fake pcscd
sockets of the selftest's own, a fake `ykman` in an image derived from the token image (its state machine: the import,
its stops, the slot's five states, every ykman operation), the real ykman of the token image against a fake pcscd (its
4:4 client), a pass-through PKCS#11 module that holds each signature until its TOUCH line is on the terminal, and
`token-polkit` against a substituted root with stand-ins for `id`, `pkaction` and `sudo`; the host's pcscd, polkit, `/etc`
and any YubiKey are never touched. Not measured there, each with the step that measures it on the owner's machine (The
token): ykcs11 itself (labels, PIN flags, the PIV PIN policy — steps 8, 9, 10), the polkit rule and the 4:4 client
against a real pcscd (steps 1, 3, 8), ykman 5.6.1 against a real token (steps 1, 4, 5 and its second run), the touch
itself and the token's own wait for it (steps 5, 10).

Not measured, because this uid cannot read them: root's and the docker daemon's memory (the containers run with
`--log-driver none`, so the daemon keeps no log of their output; the flag is measured, the daemon's side is not), kernel
pipe buffers, and stored core dumps. Swap and the core dump handler are only reported. Not measured here at all: the
download branch of `image` against the real registry (a fake docker stands in for it), `docker image prune` itself
(the cells read the dangling list it acts on), and Docker's containerd image store (the first `make image && make key
&& make verify` on such a machine is the test).
