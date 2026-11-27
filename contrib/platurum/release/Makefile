# Platurum release keys on this computer: the developer key, the Play upload key, their check, the signing-image pin.
# Every target is one call of release-key.sh next to this file; README.md, "From a fresh clone (make)".
#
#   make -C contrib/platurum/release image          get the key image (the only step that may use the network)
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
#   make -C contrib/platurum/release release TAG=vX.Y.Z [SIGN_WITH=keystore] [RELEASE_ROOT=/abs] [SEED_CACHE=/abs]
#                                                   build TAG's release APK, sign it with the developer key (the token;
#                                                   SIGN_WITH=keystore: KEY_DIR/developer.p12) and file it
#                                                   (release-tag.sh; README "The release command")
#   make -C contrib/platurum/release selftest       the selftest (build machine; from another clone of the repository:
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
    token-info token-piv-info token-change-pin token-change-puk token-change-management-key token-unblock-pin token-piv-reset \
    token-slot-clear token-cert-export

ifeq ($(wildcard release-key.sh),)
$(error run this Makefile from its own directory: make -C contrib/platurum/release <target>)
endif

# DIR= (another spelling) would otherwise be ignored and the key made in the default directory
ifeq ($(origin DIR),command line)
$(error release keys: DIR= is not read; the key directory is KEY_DIR=/absolute/path)
endif

# command-line definitions are not handed on in MAKEFLAGS; KEY_DIR and the pin variables are exported explicitly below
MAKEOVERRIDES :=

# the internal variables below are `override`: a command-line or `make -e` value cannot replace the mode whitelist,
# the KEY_DIR check or the shell that runs them
override SHELL := /bin/sh
override .SHELLFLAGS := -c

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
export KEY_DIR KEY_NAME SIGN_IMAGE REVIEWED_ID IN OUT TAG RELEASE_ROOT SEED_CACHE
unexport PASSWORD_MODE SIGN_WITH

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
	@case "$$TAG" in v*) ;; *) echo "release: give TAG=vMAJOR.MINOR.PATCH" >&2; exit 1 ;; esac
	bash release-tag.sh "$$TAG" --key-dir "$$KEY_DIR" $(SIGN_FLAGS) $${RELEASE_ROOT:+--out-root "$$RELEASE_ROOT"} $${SEED_CACHE:+--seed-cache "$$SEED_CACHE"}

selftest:
	bash release-key.sh selftest
