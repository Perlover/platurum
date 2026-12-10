# Platurum release keys on this computer: the developer key, the Play upload key, their check, the signing-image pin.
# Every target is one call of release-key.sh next to this file (selftest: through the project's test queue and the
# machine's heavy-work lock, ../tests/heavy-lock.sh); README.md, "From a fresh clone (make)".
#
#   make -C contrib/platurum/release image          get the key image (a network step; play-upload is the other one)
#   make -C contrib/platurum/release key            create the developer key   in KEY_DIR
#   make -C contrib/platurum/release upload-key     create the Play upload key in KEY_DIR
#   make -C contrib/platurum/release verify         check the keys in KEY_DIR
#   make -C contrib/platurum/release pin SIGN_IMAGE=sha256:... REVIEWED_ID=sha256:...
#                                                   pin the signing image you built and reviewed, for KEY_NAME
#   make -C contrib/platurum/release token-image    build the token image from KEY_NAME's pinned signing image (network)
#   make -C contrib/platurum/release token-polkit   write the polkit rule that lets your containers reach pcscd (sudo, after y)
#   make -C contrib/platurum/release token-import   import KEY_NAME's .p12 into slot 9c of the inserted YubiKey (ykman in
#                                                   the token image, offline; touch policy always)
#   make -C contrib/platurum/release token-info | token-piv-info | token-change-pin | token-change-puk
#                                    | token-change-management-key | token-unblock-pin | token-piv-reset | token-slot-clear
#                                                   one ykman operation on the one inserted YubiKey, in the token image
#   make -C contrib/platurum/release token-cert-export OUT=/abs/developer.cert.pem
#                                                   write slot 9c's certificate (only if it is KEY_NAME's) to OUT
#   make -C contrib/platurum/release token-pin-file write KEY_NAME.token-pin, the token PIN typed twice
#   make -C contrib/platurum/release token-check    find the inserted token with KEY_NAME's certificate (no PIN)
#   make -C contrib/platurum/release token-sign IN=/abs/in.apk OUT=/abs/out.apk
#                                                   sign IN with the key in the token (APK or AAB)
#   make -C contrib/platurum/release release TAG=vX.Y.Z [SIGN=both|aab|apk] [SIGN_WITH=keystore] [RELEASE_ROOT=/abs]
#                                            [SEED_CACHE=/abs]
#                                                   build TAG's release APK and AAB, sign the APK with the developer key
#                                                   (the token; SIGN_WITH=keystore: KEY_DIR/developer.p12) and the AAB
#                                                   with the upload key file, and file them (release-tag.sh; README "The
#                                                   release command"). SIGN=aab: the AAB alone, no token, no prompt
#                                                   (upload.password required), the unsigned APK kept for export;
#                                                   SIGN=apk: the APK alone. After the checks of the options, the tag,
#                                                   its branch and its version, and before the release notes, the
#                                                   versionCodes, the codes log, the keys, the token and any build:
#                                                   refused unless the tag's commit has a green emulator smoke of every
#                                                   scenario by an unmodified harness. The order: commit the raised
#                                                   PLATURUM_VERSION → make -C contrib/platurum/emulator smoke
#                                                   REF=<that commit> → tag that same commit → release (BR-534; no flag
#                                                   skips it, a rehearsal neither)
#   make -C contrib/platurum/release release-export TAG=vX.Y.Z EXPORT=/abs [RELEASE_ROOT=/abs]
#                                                   copy the kept unsigned APK and its .sha256 into EXPORT
#   make -C contrib/platurum/release release-finish TAG=vX.Y.Z SIGNED=/abs/signed.apk [RELEASE_ROOT=/abs]
#                                                   accept the APK signed on another computer (token-sign) only if it is
#                                                   the kept build plus the developer key's signature, and file it (the
#                                                   same smoke gate as release)
#   make -C contrib/platurum/release password-file  write KEY_DIR/upload.password for the existing upload key (typed
#                                                   twice, proven to open it); afterwards any process of this user can
#                                                   sign an AAB with it
#   make -C contrib/platurum/release pepk PEPK_JAR=/abs/pepk.jar ENC_KEY=/abs/encryption_public_key.pem OUT=/abs/x.zip
#                                                   run Google Play's PEPK on KEY_NAME's .p12 offline in the key image
#   make -C contrib/platurum/release play-upload TAG=vX.Y.Z [CONFIRM=<versionCode>] [RELEASE_ROOT=/abs]
#                                                   send RELEASE_ROOT's Platurum-<V>-aab/ (make release SIGN=aab) and
#                                                   the tag's release notes to Google Play's INTERNAL testing track through
#                                                   the API with KEY_DIR/play-service-account.json (play-upload.py; README
#                                                   "The release command"); asks [y/N] before the commit, or CONFIRM= the
#                                                   versionCode commits without asking; never production (TRACK= refused)
#   make -C contrib/platurum/release play-listings [CONFIRM=<number of languages>] [NOT_SENT_FOR_REVIEW=1]
#                                                   create, in one edit, the Google Play store listing of every language of
#                                                   HEAD's contrib/platurum/play-listing that Play does not list yet, through
#                                                   the API with KEY_DIR/play-service-account.json (play-upload.py --listings;
#                                                   README "The release command"); a language Play lists is never written;
#                                                   asks [y/N] before the commit, or CONFIRM= the number of languages to
#                                                   create commits without asking; NOT_SENT_FOR_REVIEW=1 holds them for the
#                                                   owner's "Send for review" in Play Console
#   make -C contrib/platurum/release play-images SHOTS=/abs [CONFIRM=<number of languages>] [NOT_SENT_FOR_REVIEW=1] [DRY_RUN=1]
#                                                   replace, in one edit, the Google Play PHONE screenshots of every
#                                                   store-listing language of SHOTS (one directory per catalogue, 7 frames
#                                                   0[1-7]-<scene>.png each) whose screenshots in Play are not already
#                                                   these 7 in order (play-upload.py --images; README "The release
#                                                   command"); tablets, the feature graphic, the icon and the languages
#                                                   not in SHOTS are never written; asks [y/N] before the commit, or
#                                                   CONFIRM= the number of languages to replace commits without asking;
#                                                   DRY_RUN=1 runs everything up to Google's validate and deletes the edit
#   make -C contrib/platurum/release selftest       the selftest through the project's test queue, then the heavy-work
#                                                   lock (build machine; from another clone of the repository:
#                                                   PLATURUM_BUILD_DIR=<the .apk-build with the test APK> make ...)
#
# No variable of this Makefile ever holds a password or a PIN, and no target reads a key file. Only a value given on the make
# command line counts: a variable of the same name exported in the shell is ignored, so it cannot move the key or
# change the password mode unseen. One exception: make reads a definition inside an exported MAKEFLAGS or GNUMAKEFLAGS
# as a command-line value. The key directory is KEY_DIR=; DIR= is refused, not ignored.

.NOTPARALLEL:
.SUFFIXES:
.DEFAULT_GOAL := help
.PHONY: help image key upload-key verify pin token-image token-polkit token-import token-pin-file token-check token-sign release selftest \
    release-export release-finish password-file pepk play-upload play-listings play-images \
    token-info token-piv-info token-change-pin token-change-puk token-change-management-key token-unblock-pin token-piv-reset \
    token-slot-clear token-cert-export

ifeq ($(wildcard release-key.sh),)
$(error run this Makefile from its own directory: make -C contrib/platurum/release <target>)
endif

# DIR= (another spelling) would otherwise be ignored and the key made in the default directory
ifeq ($(origin DIR),command line)
$(error release keys: DIR= is not read; the key directory is KEY_DIR=/absolute/path)
endif

# play-upload sends to the internal testing track only (BR-252); a TRACK= would otherwise be ignored unseen
ifeq ($(origin TRACK),command line)
$(error play-upload: TRACK= is not read; play-upload sends to the internal testing track only, production is a tap in Play Console)
endif

# play-images' dry run (BR-474, E8): a DRY_RUN from the environment would be ignored below and the run commit; refused
ifneq ($(filter environment%,$(origin DRY_RUN)),)
$(error play-images: DRY_RUN= counts only on the make command line; unset it in the environment)
endif

# command-line definitions are not handed on in MAKEFLAGS; KEY_DIR and the pin variables are exported explicitly below
MAKEOVERRIDES :=

# the internal variables below are `override`: a command-line or `make -e` value cannot replace the mode whitelist,
# the KEY_DIR check or the shell that runs them
override SHELL := /bin/sh
override .SHELLFLAGS := -c
# the project's test queue (scripts/test-lock): the selftest runs inside it
override TEST_RUN := ../../../scripts/test-lock

ifneq ($(origin KEY_DIR),command line)
override KEY_DIR := $(if $(HOME),$(HOME)/.local/share/platurum-release)
endif
ifneq ($(origin PASSWORD_MODE),command line)
override PASSWORD_MODE := generate
endif
ifneq ($(origin KEY_NAME),command line)
override KEY_NAME := developer
endif
ifneq ($(origin SIGN_IMAGE),command line)
override SIGN_IMAGE := electrum-android-builder-img-platurum:latest
endif
ifneq ($(origin REVIEWED_ID),command line)
override REVIEWED_ID :=
endif
ifneq ($(origin IN),command line)
override IN :=
endif
ifneq ($(origin OUT),command line)
override OUT :=
endif
ifneq ($(origin TAG),command line)
override TAG :=
endif
ifneq ($(origin RELEASE_ROOT),command line)
override RELEASE_ROOT :=
endif
ifneq ($(origin SEED_CACHE),command line)
override SEED_CACHE :=
endif
ifneq ($(origin SIGN_WITH),command line)
override SIGN_WITH := token
endif
ifneq ($(origin SIGN),command line)
override SIGN := both
endif
ifneq ($(origin EXPORT),command line)
override EXPORT :=
endif
ifneq ($(origin SIGNED),command line)
override SIGNED :=
endif
ifneq ($(origin PEPK_JAR),command line)
override PEPK_JAR :=
endif
ifneq ($(origin ENC_KEY),command line)
override ENC_KEY :=
endif
ifneq ($(origin CONFIRM),command line)
override CONFIRM :=
endif
ifneq ($(origin NOT_SENT_FOR_REVIEW),command line)
override NOT_SENT_FOR_REVIEW :=
endif
ifneq ($(origin SHOTS),command line)
override SHOTS :=
endif
ifneq ($(origin DRY_RUN),command line)
override DRY_RUN :=
endif
export KEY_DIR KEY_NAME SIGN_IMAGE REVIEWED_ID IN OUT TAG RELEASE_ROOT SEED_CACHE EXPORT SIGNED PEPK_JAR ENC_KEY CONFIRM SHOTS
unexport PASSWORD_MODE SIGN_WITH SIGN NOT_SENT_FOR_REVIEW DRY_RUN

# the password mode becomes literal flags; any other value stops here and is not echoed
ifeq ($(PASSWORD_MODE),generate)
override PASSWORD_FLAGS := --password generate
else ifeq ($(PASSWORD_MODE),tty)
override PASSWORD_FLAGS := --password tty --store-password
else
override PASSWORD_FLAGS :=
endif

# the signing mode of release becomes literal flags; any other value stops here and is not echoed
ifeq ($(SIGN_WITH),token)
override SIGN_FLAGS := --sign-with token
else ifeq ($(SIGN_WITH),keystore)
override SIGN_FLAGS := --sign-with keystore
else
override SIGN_FLAGS :=
endif

# what release signs becomes literal flags; any other value stops here and is not echoed
ifeq ($(SIGN),both)
override SIGN_MODE_FLAGS := --sign both
else ifeq ($(SIGN),aab)
override SIGN_MODE_FLAGS := --sign aab
else ifeq ($(SIGN),apk)
override SIGN_MODE_FLAGS := --sign apk
else
override SIGN_MODE_FLAGS :=
endif

# play-listings' review mode (BR-365): only the literal 1 holds the listings for the owner's "Send for review"; empty adds
# nothing; any other value stops here and is not echoed
ifeq ($(NOT_SENT_FOR_REVIEW),1)
override REVIEW_FLAGS := --not-sent-for-review
else ifeq ($(NOT_SENT_FOR_REVIEW),)
override REVIEW_FLAGS :=
else
$(error play-listings: NOT_SENT_FOR_REVIEW= takes 1 or nothing)
endif

# play-images' dry run (BR-474): only the literal 1; empty adds nothing; any other value stops here and is not echoed
ifeq ($(DRY_RUN),1)
override DRY_FLAGS := --dry-run
else ifeq ($(DRY_RUN),)
override DRY_FLAGS :=
else
$(error play-images: DRY_RUN= takes 1 or nothing)
endif

override define need_dir
@case "$$KEY_DIR" in /*) ;; *) echo "release keys: KEY_DIR must be an absolute path (empty or relative; with HOME empty give KEY_DIR=/...)" >&2; exit 1 ;; esac
endef

override define need_io
@case "$$IN" in /*) ;; *) echo "release keys: IN must be an absolute path" >&2; exit 1 ;; esac; case "$$OUT" in /*) ;; *) echo "release keys: OUT must be an absolute path" >&2; exit 1 ;; esac
endef

override define need_mode
@$(if $(PASSWORD_FLAGS),:,echo "release keys: PASSWORD_MODE must be generate or tty" >&2; exit 1)
endef

help:
	@sed -n '/^$$/q;p' Makefile

image:
	bash release-key.sh image

key:
	$(need_dir)
	$(need_mode)
	bash release-key.sh create --dir "$$KEY_DIR" --name developer $(PASSWORD_FLAGS)

upload-key:
	$(need_dir)
	$(need_mode)
	bash release-key.sh create --dir "$$KEY_DIR" --name upload $(PASSWORD_FLAGS)

verify:
	$(need_dir)
	bash release-key.sh check --dir "$$KEY_DIR" --name developer
	@if [ -e "$$KEY_DIR/upload.p12" ] || [ -L "$$KEY_DIR/upload.p12" ]; then \
	    echo 'bash release-key.sh check --dir "$$KEY_DIR" --name upload'; \
	    bash release-key.sh check --dir "$$KEY_DIR" --name upload; \
	else echo "upload: no upload.p12 in KEY_DIR, skipped"; fi

pin:
	$(need_dir)
	bash release-key.sh pin --expect "$$KEY_DIR/$$KEY_NAME.cert-sha256" --image "$$SIGN_IMAGE" --reviewed "$$REVIEWED_ID"

token-image:
	$(need_dir)
	bash release-key.sh token-image --expect "$$KEY_DIR/$$KEY_NAME.cert-sha256"

token-polkit:
	bash release-key.sh token-polkit

token-import:
	$(need_dir)
	bash release-key.sh token-import --dir "$$KEY_DIR" --name "$$KEY_NAME"

token-info token-piv-info token-change-pin token-change-puk token-change-management-key token-unblock-pin token-piv-reset token-slot-clear:
	$(need_dir)
	bash release-key.sh token-ykman --expect "$$KEY_DIR/$$KEY_NAME.cert-sha256" $(patsubst token-%,%,$@)

token-cert-export:
	$(need_dir)
	@case "$$OUT" in /*) ;; *) echo "release keys: OUT must be an absolute path" >&2; exit 1 ;; esac
	bash release-key.sh token-ykman --expect "$$KEY_DIR/$$KEY_NAME.cert-sha256" --out "$$OUT" cert-export

token-pin-file:
	$(need_dir)
	bash release-key.sh token-pin-file --dir "$$KEY_DIR" --name "$$KEY_NAME"

token-check:
	$(need_dir)
	bash release-key.sh token-check --expect "$$KEY_DIR/$$KEY_NAME.cert-sha256"

token-sign:
	$(need_dir)
	$(need_io)
	bash release-key.sh sign --token --expect "$$KEY_DIR/$$KEY_NAME.cert-sha256" --pin-file "$$KEY_DIR/$$KEY_NAME.token-pin" "$$IN" "$$OUT"

release:
	$(need_dir)
	@$(if $(SIGN_FLAGS),:,echo "release: SIGN_WITH must be token or keystore" >&2; exit 1)
	@$(if $(SIGN_MODE_FLAGS),:,echo "release: SIGN must be both, aab or apk" >&2; exit 1)
	@case "$$TAG" in v*) ;; *) echo "release: give TAG=vMAJOR.MINOR.PATCH" >&2; exit 1 ;; esac
	bash release-tag.sh "$$TAG" --key-dir "$$KEY_DIR" $(SIGN_FLAGS) $(SIGN_MODE_FLAGS) $${RELEASE_ROOT:+--out-root "$$RELEASE_ROOT"} $${SEED_CACHE:+--seed-cache "$$SEED_CACHE"}

release-export:
	@case "$$TAG" in v*) ;; *) echo "release: give TAG=vMAJOR.MINOR.PATCH" >&2; exit 1 ;; esac
	@case "$$EXPORT" in /*) ;; *) echo "release: EXPORT must be an absolute path" >&2; exit 1 ;; esac
	bash release-tag.sh "$$TAG" --export "$$EXPORT" $${RELEASE_ROOT:+--out-root "$$RELEASE_ROOT"}

release-finish:
	$(need_dir)
	@case "$$TAG" in v*) ;; *) echo "release: give TAG=vMAJOR.MINOR.PATCH" >&2; exit 1 ;; esac
	@case "$$SIGNED" in /*) ;; *) echo "release: SIGNED must be an absolute path" >&2; exit 1 ;; esac
	bash release-tag.sh "$$TAG" --finish "$$SIGNED" --key-dir "$$KEY_DIR" $${RELEASE_ROOT:+--out-root "$$RELEASE_ROOT"}

password-file:
	$(need_dir)
	bash release-key.sh password-file --dir "$$KEY_DIR" --name upload

pepk:
	$(need_dir)
	@case "$$PEPK_JAR" in /*) ;; *) echo "release keys: PEPK_JAR must be an absolute path" >&2; exit 1 ;; esac
	@case "$$ENC_KEY" in /*) ;; *) echo "release keys: ENC_KEY must be an absolute path" >&2; exit 1 ;; esac
	@case "$$OUT" in /*) ;; *) echo "release keys: OUT must be an absolute path" >&2; exit 1 ;; esac
	bash release-key.sh pepk --dir "$$KEY_DIR" --name "$$KEY_NAME" --jar "$$PEPK_JAR" --enc-key "$$ENC_KEY" --out "$$OUT"

play-upload:
	$(need_dir)
	@case "$$TAG" in v*) ;; *) echo "play-upload: give TAG=vMAJOR.MINOR.PATCH" >&2; exit 1 ;; esac
	@[ -z "$(REVIEW_FLAGS)" ] || { echo "play-upload: NOT_SENT_FOR_REVIEW= is read by make play-listings and play-images only (the store listings and screenshots)" >&2; exit 1; }
	@[ -z "$(DRY_FLAGS)$$SHOTS" ] || { echo "play-upload: SHOTS= and DRY_RUN= are read by make play-images only; play-upload has no dry run" >&2; exit 1; }
	python3 -I -B play-upload.py "$$TAG" --key-dir "$$KEY_DIR" $${RELEASE_ROOT:+--out-root "$$RELEASE_ROOT"} $${CONFIRM:+--confirm "$$CONFIRM"}

play-listings:
	$(need_dir)
	@[ -z "$(DRY_FLAGS)$$SHOTS" ] || { echo "play-listings: SHOTS= and DRY_RUN= are read by make play-images only; play-listings has no dry run" >&2; exit 1; }
	python3 -I -B play-upload.py --listings --key-dir "$$KEY_DIR" $${CONFIRM:+--confirm "$$CONFIRM"} $(REVIEW_FLAGS)

play-images:
	$(need_dir)
	@case "$$SHOTS" in /*) ;; *) echo "play-images: give SHOTS=/absolute/dir (one directory per store-listing catalogue)" >&2; exit 1 ;; esac
	python3 -I -B play-upload.py --images "$$SHOTS" --key-dir "$$KEY_DIR" $${CONFIRM:+--confirm "$$CONFIRM"} $(REVIEW_FLAGS) $(DRY_FLAGS)

# the order: refuse a caller holding the heavy-work lock, wait for it holding nothing, then the test queue, then the
# heavy-work lock — the selftest reads the builder image's ID once at start and signs with it for minutes, while every
# APK build re-runs `docker build` of that image (contrib/android/build.sh)
selftest:
	bash ../tests/heavy-lock.sh check
	bash ../tests/heavy-lock.sh prewait
	$(TEST_RUN) bash ../tests/heavy-lock.sh run -- bash release-key.sh selftest
