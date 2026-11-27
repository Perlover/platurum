# Platurum release key

One developer key signs every public Platurum APK (the website, F-Droid if possible) and is the app-signing key in
Google Play; a separate upload key signs the AAB sent to Play. Together with the package name the developer key
identifies the app forever: an APK signed by another key cannot update an installed one.
The debug key of the test builds (`android_debug.keystore`, password `unsafepassword`) never signs anything public.

`release-key.sh` creates a key, checks it, pins the signing image, signs an APK or an AAB, and verifies a signed file.
Everything that touches the key runs in an offline container (`--network none`, never pulled) with this uid, a
read-only root, no capabilities, a core size limit of 0, and only the mounts it needs: the keystore (read-only), the
input or the certificate (read-only), one staging directory. The docker daemon must be local (a unix socket):
`DOCKER_HOST` or a docker context pointing anywhere else is refused, because the password travels to the daemon
through the docker CLI's standard input. `Makefile` next to the script runs the same commands for the maintainer.

## From a fresh clone (make)

On the maintainer's own computer, alone, with nothing of the build machine:

1. `git clone` the code repository from git.perlover.com and `cd` into it.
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
   password is the content of `NAME.password` (copy it with a clipboard tool, e.g. `xclip -selection clipboard <
   NAME.password` or `wl-copy < NAME.password`, and clear the clipboard after pasting; `cat` would leave it in the
   terminal's scrollback); attach `NAME.p12`; put `NAME.cert-sha256` (the public fingerprint) and `NAME.cert.pem`
   into the notes or as attachments — they are public. Then the copy off this computer (Backups, below).
8. Restore test before deleting anything: in a new directory (`mkdir -m 700`), save from KeePass only `NAME.p12` and
   the public `NAME.cert.pem` and `NAME.cert-sha256` — no password file — and `chmod 600 NAME.p12` (KeePass saves
   attachments as 0644, and `check`/`sign` refuse that). Then `make -C contrib/platurum/release verify KEY_DIR=<that
   directory>`: with no `NAME.password` there it asks for each key's password at the terminal; paste it from the
   KeePass entry, which tests the copy of the password you keep. Then delete that directory.
9. Removal comes last, in this order: the KeePass entries and the copy off this computer, both checked (steps 7–8);
   the PEPK export of the developer key for Play App Signing (Google Play, below; it needs `developer.p12`); the
   import into both YubiKeys (BR-221, not built yet); only then `rm` the `NAME.p12` and `NAME.password` files of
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

`make -C contrib/platurum/release help` lists the targets; `import` (the YubiKey, BR-221) is not built yet. The
selftest needs the builder image and a test APK, so it runs on the build machine only (Selftest, below).

```
release-key.sh image
release-key.sh create --dir DIR --name developer --password generate
release-key.sh create --dir DIR --name upload    --password generate
release-key.sh check  --dir DIR --name developer
release-key.sh pin    --expect DIR/developer.cert-sha256 --image sha256:<the ID your build printed> \
                      --reviewed sha256:<the same ID>
release-key.sh sign   --keystore DIR/developer.p12 --name developer --expect DIR/developer.cert-sha256 \
                      --password-file DIR/developer.password  Platurum-unsigned.apk  Platurum.apk
release-key.sh sign   --keystore DIR/upload.p12 --name upload --expect DIR/upload.cert-sha256 \
                      --password-file DIR/upload.password  Platurum-unsigned.aab  Platurum.aab
release-key.sh verify --expect DIR/developer.cert-sha256 Platurum.apk
release-key.sh selftest
```

## What `create` makes

| File | Content | Mode |
|---|---|---|
| `NAME.p12` | PKCS12 keystore, RSA 4096, alias NAME, validity 12000 days, DN `CN=Platurum, O=Perlover Traffic s.r.o.` | 0600 |
| `NAME.password` | the keystore password, one line (generated: 43 characters `[A-Za-z0-9]` from the kernel CSPRNG) | 0600 |
| `NAME.cert.pem` | the public certificate | 0644 |
| `NAME.cert-sha256` | the certificate's SHA-256, 64 hex digits; the public fingerprint | 0644 |

`pin` adds `NAME.image-id` (0644) on the machine that signs.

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
private key matches the certificate without ever leaving the keystore. It writes nothing. Before it reads anything it
refuses a keystore or password file that is not a regular file of this uid with mode 0600 or 0400 (a symlink
included), an empty password file, and a key directory inside a git work tree or a Syncthing folder; a password file
without a final newline is read as its one line.

## The image pin

Two images touch the keys, and nothing runs by a tag:
- the key image (`KEY_IMAGE` in `release-key.sh`, a public JRE image by digest) for `create` and `check`; it is the
  same on every machine and changes only by a reviewed code change of that line;
- the signing image (apksigner, zipalign, jarsigner: an image built from `contrib/android/Dockerfile`, the builder
  image of the APK builds) for `sign` and `verify`, pinned per key and per machine.

`pin --expect DIR/NAME.cert-sha256 --image IMAGE --reviewed ID` (`make pin SIGN_IMAGE=… REVIEWED_ID=…`) is the step
after a review, and ID must be the ID of an image you built yourself from the commit you reviewed. In a fresh clone
checked out at that commit, read `contrib/android/Dockerfile` and the files it copies, then build it there without a
tag, as `contrib/android/build.sh` does: `docker build -q --build-arg UID="$(id -u)" --file contrib/android/Dockerfile .`
(`-q` prints only the image's ID; add `--no-cache` so that no layer is reused from an earlier build on that machine).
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

Never put DIR inside the code repository: the build container mounts it.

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
2. Run PEPK on this machine, offline, with the developer keystore, roughly:
   `java -jar pepk.jar --keystore=developer.p12 --alias=developer --output=developer-pepk.zip --include-cert
   --rsa-aes-encryption --encryption-key-path=encryption_public_key.pem` (PEPK asks for the password) and upload the
   zip. Not automated here, on purpose. Delete the zip afterwards.
3. Create the upload key (`create --name upload`), upload `upload.cert.pem` in the same page, and sign every AAB with
   it (`sign … .aab`). A lost or leaked upload key can be reset through Play support; the app-signing key cannot.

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
password file) on a host whose `kernel.core_pattern` starts with `|`, the script prints one
`release-key: WARNING: kernel.core_pattern pipes core dumps to a handler …` line before the prompt. `selftest` prints
which case the host is.

## Half-runs

- `create` killed with SIGKILL leaves `DIR/.create.XXXXXX` (0700); it may hold the generated password and an
  unfinished keystore. No final file is placed in that case. Delete the directory by hand once no `create` runs.
  Any other failure or a normal signal removes it.
- `sign` killed with SIGKILL may leave `OUTDIR/.sign.XXXXXX` with an unverified signed copy (no secret). Delete it.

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

`release-key.sh selftest [--apk TEST_APK]` (`make selftest`), run from a git work tree of this repository (one cell
checks its `.gitignore`) on a machine with the key image, the builder image and a test APK, creates throwaway keys in
a temporary directory and deletes them at the end (a few minutes). Its default test APK lies in the `.apk-build`
directory next to the clone's main git directory; from another clone give that directory in the environment,
`PLATURUM_BUILD_DIR=/path/to/.apk-build make -C contrib/platurum/release selftest`, or the APK itself,
`release-key.sh selftest --apk FILE` (its `.txt` from `build-test-apk.sh` next to it). Every run gets a temporary HOME, so the real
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
  stderr (copied by the shim; they carry the containers' output, the same bytes the daemon's log driver records);
- in any file of the temporary tree except the run's known password files.

Not measured, because this uid cannot read them: root's and the docker daemon's memory, the daemon's own copy of
container output (a json-file log is deleted with the container; a journald log driver would keep it), kernel pipe
buffers, and stored core dumps. Swap and the core dump handler are only reported. Not measured here at all: the
download branch of `image` against the real registry (a fake docker stands in for it), `docker image prune` itself
(the cells read the dangling list it acts on), and Docker's containerd image store (the first `make image && make key
&& make verify` on such a machine is the test).
