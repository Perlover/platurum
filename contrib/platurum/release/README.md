# Platurum release key

One developer key signs every public Platurum APK (the site, F-Droid if possible) and is the app-signing key in
Google Play; a separate upload key signs the AAB sent to Play. Together with the package name (BR-20) the developer
key identifies the app forever: an APK signed by another key cannot update an installed one.
The debug key of the test builds (`android_debug.keystore`, password `unsafepassword`) never signs anything public.

`release-key.sh` creates a key, signs an APK or an AAB, and verifies a signed file. Everything that touches the key
runs in an offline container of the image `electrum-android-builder-img-platurum:latest` (keytool, apksigner,
jarsigner), with this uid, a read-only root, no capabilities, no core dumps, and only three mounts: the keystore
(read-only), the input (read-only), one staging directory.

```
release-key.sh create --dir DIR --name developer --password generate
release-key.sh create --dir DIR --name upload    --password generate
release-key.sh sign   --keystore DIR/developer.p12 --name developer --expect DIR/developer.cert-sha256 \
                      --password-file DIR/developer.password  Platurum-unsigned.apk  Platurum.apk
release-key.sh sign   --keystore DIR/upload.p12 --name upload --expect DIR/upload.cert-sha256 \
                      --password-file DIR/upload.password  Platurum-unsigned.aab  Platurum.aab
release-key.sh verify --expect developer.cert-sha256 Platurum.apk
release-key.sh selftest
```

## What `create` makes

| File | Content | Mode |
|---|---|---|
| `NAME.p12` | PKCS12 keystore, RSA 4096, alias NAME, validity 12000 days, DN `CN=Platurum, O=Perlover Traffic s.r.o.` | 0600 |
| `NAME.password` | the keystore password, one line (generated: 43 characters `[A-Za-z0-9]` from the kernel CSPRNG) | 0600 |
| `NAME.cert.pem` | the public certificate | 0644 |
| `NAME.cert-sha256` | the certificate's SHA-256, 64 hex digits; the public fingerprint | 0644 |

The DN is permanent and public: it is in every signed release. Confirmed by the owner 26.11.2026.

`create` never overwrites a file and refuses a DIR inside a git work tree or a git dir (any `.git` above it, or git
itself says so) and inside a Syncthing folder (a `.stfolder` above it): a key there would be committed or copied off
the machine without anyone deciding it. The keystore is placed last, so `NAME.p12` never exists without the other
three files. The password reaches keytool only through the container's standard input; it is never printed.

Password modes:
- `--password generate` — the script makes the password and writes it into `NAME.password` only.
- `--password tty` — typed twice at the terminal, never echoed; at least 16 printable ASCII characters, no leading or
  trailing space. With `--store-password` it is written into `NAME.password`; without it no password file exists and
  every `sign` must use `--password-tty`.

## What `sign` and `verify` check

`sign` refuses an existing OUT, a keystore or password file that is not 0600/0400 and owned by this uid, or that lives
in a git or Syncthing folder. It signs into a staging directory next to OUT and moves the file to OUT only after it
has verified; any failure (a foreign key, a wrong password, a mismatch) leaves nothing at OUT.

- APK: the input must already be aligned (`zipalign -c -P 16 4`; an unaligned input is refused, never re-aligned,
  because a re-aligned file is no longer the build that was made). Signed with APK Signature Scheme v2 and v3 (no v1:
  the minimum Android version is 8.0, API 26; no v4) and `--alignment-preserved true`: every zip entry keeps its
  offset, which F-Droid's apksigcopier needs. Verified: v2 and v3 present, exactly one signer, no v1 signature
  files, the signer certificate's SHA-256 equal to the expected file.
- AAB: refused if already signed; signed with `jarsigner` (SHA256withRSA, SHA-256 digests). Verified:
  `jarsigner -verify -strict` exits 4 exactly (a self-signed certificate and nothing else: an entry added after
  signing gives 20), one signer certificate, its SHA-256 equal to the expected file.

`verify` is the same check without the key and the password; anyone with the public fingerprint can run it.

## Where the key and the password live — OWNER'S DECISION (gap)

> **GAP-1 (owner):** which DIR, and which password mode. Until he answers, the coordinator does not run `create`.

| Option | Who can read the key and the password | Who can sign |
|---|---|---|
| A. DIR outside any git tree and Syncthing folder, e.g. `~/.local/share/platurum-release/` (0700), password file in it (`generate`, or `tty --store-password`) — his decision of 21.11, valid until Google Play | every process of this uid (each agent session included) and root | the chain, without him |
| B. As A, but `--password tty` without storing it | the keystore: this uid and root; the password: only him (typed at each sign) | only him, at a terminal |
| C. A separate system user owns DIR; this uid may run only `sign` through a sudo rule (his admin step) | that user and root | the chain, but it cannot copy the key |

Signing is always a separate step after `contrib/android/build.sh qml <arch> release-unsigned`: the build container
(hundreds of build dependencies) never sees the key or the password. Never put DIR inside the code repository:
the build container mounts it.

> **GAP-2 (owner): «the key encrypted in a repository, as in Tolmach».** The keystore is encrypted by its password, but
> the code repository is excluded: the build container mounts it, and `.gitignore` here ignores `*.p12 *.pfx *.jks
> *.keystore *.password`. Any other repository is a new remote, which this project's rules forbid without his word.
> If he wants it, he copies `NAME.p12` (never the password) into his private repository by hand.

## Backups — two, off the machine

Lost key = no update ever again for anyone who installed the APK from the site or from F-Droid with the developer
signature. Keep two copies of `NAME.p12` + `NAME.cert-sha256` off this computer on two different media (for example
two USB sticks in two places), and the password separately (his password manager and paper). Not in a Syncthing
folder (`create` refuses that for the live copy for the same reason). After making a backup, check it: `sign` a
copy of any APK with the backup keystore and the password, then `verify` it against `NAME.cert-sha256`.

> **GAP-4 (owner):** which media and places.

## The fingerprint on the site

The Download page (BR-206) publishes, next to each APK and its file SHA-256, the developer certificate's SHA-256
(`developer.cert-sha256`). A user can check an APK with `apksigner verify --print-certs Platurum.apk` (line
`Signer #1 certificate SHA-256 digest`) or with an app such as AppVerifier; Android itself refuses an update signed
by another key.

## Google Play

Play App Signing with our own key, and a separate upload key, as Play requires:
1. In Play Console, at the first release: App integrity → App signing → choose to use your own key, «Export and upload
   a key from Java keystore». The page gives the PEPK tool (`pepk.jar`) and Google's encryption public key: the owner
   downloads them himself.
2. He runs PEPK on this machine, offline, with the developer keystore, roughly:
   `java -jar pepk.jar --keystore=developer.p12 --alias=developer --output=developer-pepk.zip --include-cert
   --rsa-aes-encryption --encryption-key-path=encryption_public_key.pem` (PEPK asks for the password) and uploads the
   zip. Not automated here, on purpose. Delete the zip afterwards.
   > **GAP-3:** not verified that PEPK reads a PKCS12 keystore written by JDK 21 (newer PBE defaults); if it does not,
   > try the JDK 21 of the image, or ask before converting anything.
3. Create the upload key (`create --name upload`), upload `upload.cert.pem` in the same page, and sign every AAB with
   it (`sign … .aab`). A lost or leaked upload key can be reset through Play support; the app-signing key cannot.

## F-Droid

F-Droid builds the app itself. It ships the developer's signature only for a reproducible build: its build must be
byte-identical to ours except the signature, then it copies our signature onto its build (apksigcopier; this is why
signing keeps the zip layout). Otherwise F-Droid signs with its own key, and F-Droid builds and site/Play builds do not
update each other (a user must uninstall to switch). The owner accepted that («тогда ладно»).

## Loss and leak

- **Leak of the developer key:** rotate with APK Signature Scheme v3: `apksigner rotate --out lineage --old-signer
  --ks old.p12 --new-signer --ks new.p12`, then sign by hand with `apksigner sign --ks old.p12 --next-signer --ks
  new.p12 --lineage lineage --alignment-preserved true …` (this script does not do rotation). Android 9+ (API 28)
  accepts the new key as a successor; Android 8.x (API 26–27) still checks the old one (the v2 signature). In Play: App signing → «Request
  key upgrade». Publish the new fingerprint and the reason on the site.
- **Loss of the developer key:** no rotation is possible without the old key. Play keeps working if Google holds the
  app-signing key (PEPK above); site and F-Droid users must uninstall and reinstall (after saving their 12 words).
- **Loss or leak of the upload key:** Play support resets it; nothing changes for users.

## Half-runs

- `create` killed with SIGKILL leaves `DIR/.create.XXXXXX` (0700); it may hold the generated password and an
  unfinished keystore. No final file is placed in that case. Delete the directory by hand once no `create` runs.
  Any other failure or a normal signal removes it.
- `sign` killed with SIGKILL may leave `OUTDIR/.sign.XXXXXX` with an unverified signed copy (no secret). Delete it.

## Selftest

`release-key.sh selftest [--apk TEST_APK]` creates throwaway keys in a temporary directory and deletes them at the end
(about a minute). It signs a copy of a test APK and a generated AAB, and checks the shape of a key, both password
modes on a pseudo-terminal, every refusal and failure message, the zip layout, the container flags (a logging shim
for every `docker run`, and `docker inspect` of the running containers), and that no throwaway password appears in
the argv or environment of any host process (every run under `strace`), of any container process (sampled from the
container's cgroup), in any output, or in any file except password files. Not measured, because this uid cannot read
them: root's and the docker daemon's memory, kernel pipe buffers. Swap is only reported (`swap: none` / `present`).
