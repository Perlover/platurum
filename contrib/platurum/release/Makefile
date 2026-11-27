# Platurum release keys on this computer: the developer key, the Play upload key, their check, the signing-image pin.
# Every target is one call of release-key.sh next to this file; README.md, "From a fresh clone (make)".
#
#   make -C contrib/platurum/release image          get the key image (the only step that may use the network)
#   make -C contrib/platurum/release key            create the developer key   in KEY_DIR
#   make -C contrib/platurum/release upload-key     create the Play upload key in KEY_DIR
#   make -C contrib/platurum/release verify         check the keys in KEY_DIR
#   make -C contrib/platurum/release pin REVIEWED_ID=sha256:...   pin the reviewed signing image for KEY_NAME
#
# No variable of this Makefile ever holds a password, and no target reads a key file. Only a value given on the make
# command line counts: a variable of the same name exported in the shell is ignored, so it cannot move the key or
# change the password mode unseen.

.NOTPARALLEL:
.SUFFIXES:
.DEFAULT_GOAL := help
.PHONY: help image key upload-key verify pin selftest

ifeq ($(wildcard release-key.sh),)
$(error run this Makefile from its own directory: make -C contrib/platurum/release <target>)
endif

# command-line definitions are not handed on in MAKEFLAGS; KEY_DIR and the pin variables are exported explicitly below
MAKEOVERRIDES :=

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
export KEY_DIR KEY_NAME SIGN_IMAGE REVIEWED_ID
unexport PASSWORD_MODE

# the password mode becomes literal flags; any other value stops here and is not echoed
ifeq ($(PASSWORD_MODE),generate)
PASSWORD_FLAGS := --password generate
else ifeq ($(PASSWORD_MODE),tty)
PASSWORD_FLAGS := --password tty --store-password
else
PASSWORD_FLAGS :=
endif

define need_dir
@case "$$KEY_DIR" in /*) ;; *) echo "release keys: KEY_DIR must be an absolute path (empty or relative; with HOME empty give KEY_DIR=/...)" >&2; exit 1 ;; esac
endef

define need_mode
@$(if $(PASSWORD_FLAGS),:,echo "release keys: PASSWORD_MODE must be generate or tty" >&2; exit 1)
endef

help:
	@sed -n '1,12p' Makefile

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

selftest:
	bash release-key.sh selftest

# import (BR-221, later): write the developer key into the YubiKeys' PIV slot; not built yet
