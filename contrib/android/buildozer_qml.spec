[app]

# (str) Title of your application
title = Platurum

# (str) Package name
package.name = Electrum

# (str) Package domain (needed for android/ios packaging)
package.domain = org.electrum

# (str) Source code where the main.py live
source.dir = .

# (list) Source files to include (let empty to include all the files)
source.include_exts = py,png,jpg,qml,qmltypes,ttf,txt,gif,pem,mo,json,csv,so,svg,qsb

# (list) Source files to exclude (let empty to not exclude anything)
source.exclude_exts = spec

# (list) List of directory to exclude (let empty to not exclude anything)
source.exclude_dirs =
    bin,
    build,
    dist,
    contrib,
    env,
    tests,
    fastlane,
    electrum/www,
    electrum/scripts,
    electrum/utils,
    electrum/gui/qt,
    # Platurum: the mobile app is Material 3 only; the classic QML (and the plugins' classic pages, which
    # import it) stays in the tree for merges from upstream, but is not packaged
    electrum/gui/qml/components,
    electrum/plugins/trustedcoin/qml,
    electrum/plugins/psbt_nostr/qml,
    electrum/plugins/audio_modem,
    electrum/plugins/bitbox02,
    electrum/plugins/coldcard,
    electrum/plugins/digitalbitbox,
    electrum/plugins/jade,
    electrum/plugins/keepkey,
    electrum/plugins/ledger,
    electrum/plugins/nwc,
    electrum/plugins/payserver,
    electrum/plugins/revealer,
    electrum/plugins/safe_t,
    electrum/plugins/swapserver,
    electrum/plugins/timelock_recovery,
    electrum/plugins/trezor,
    electrum/plugins/watchtower,
    packages/qdarkstyle,
    packages/qtpy,
    packages/bin,
    packages/share,
    packages/pkg_resources,
    packages/setuptools

# (list) List of exclusions using pattern matching
source.exclude_patterns = Makefile,setup*,
    # the android zxing scanner is built through the p4a recipe
    electrum/libZXing.*,
    # not reproducible:
    packages/aiohttp-*.dist-info/*,
    packages/frozenlist-*.dist-info/*

# (str) Application versioning (method 1)
version.regex = PLATURUM_VERSION = '(.*)'
version.filename = %(source.dir)s/electrum/version.py

# (str) Application versioning (method 2)
#version = 1.9.8

# (list) Application requirements
# note: versions and hashes are pinned in ./p4a_recipes/*
requirements =
    hostpython3,
    python3,
    android,
    openssl,
    libffi,
    libsecp256k1,
    pycryptodomex,
    pyqt6sip,
    pyqt6,
    libzxing

# (str) Presplash of the application
presplash.filename = %(source.dir)s/electrum/gui/icons/platurum_presplash.png

# (str) Icon of the application
# Platurum: the legacy icon only; the adaptive icon (background, foreground, monochrome) and the round icon are
# vector drawables of contrib/android/res_platurum/, wired by contrib/android/p4a_hook.py
icon.filename = %(source.dir)s/electrum/gui/icons/platurum_icon_legacy.png

# (str) Supported orientation (one of landscape, portrait or all)
orientation = portrait

# (bool) Indicate if the application should be fullscreen or not
fullscreen = False


#
# Android specific
#

# (list) Permissions
# note: ACCESS_NETWORK_STATE and RECEIVE_BOOT_COMPLETED are for the job that updates the lightning
#       gossip in the background: it waits for an unmetered network, and stays scheduled after a reboot.
#       REQUEST_IGNORE_BATTERY_OPTIMIZATIONS (Platurum, BR-27): the battery button in Settings opens Android's own
#       "let the app always run in the background?" dialog instead of the list of apps
#       (GossipSyncJobService.requestIgnoreBatteryOptimizations). Google Play restricts it: a store build drops it
#       (BR-29), the code then falls back to the list.
#       FOREGROUND_SERVICE, FOREGROUND_SERVICE_DATA_SYNC, WAKE_LOCK (Platurum, BR-134): the foreground service that keeps
#       the app reachable while a Lightning request waits (org.electrum.hold.PaymentHoldService), and its wake lock
#       while the user is in another app. A Google Play build declares the dataSync type in the Play Console.
android.permissions = INTERNET, CAMERA, WRITE_EXTERNAL_STORAGE, POST_NOTIFICATIONS, USE_BIOMETRIC, ACCESS_NETWORK_STATE, RECEIVE_BOOT_COMPLETED, REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, FOREGROUND_SERVICE, FOREGROUND_SERVICE_DATA_SYNC, WAKE_LOCK

# (int) Android API to use (compileSdkVersion and targetSdkVersion)
# note: when changing, Dockerfile also needs to be changed to install corresponding build tools
android.api = 36

# (int) Minimum API required. You will need to set the android.ndk_api to be as low as this value.
android.minapi = 26

# (str) Android NDK version to use
android.ndk = 28c

# (int) Android NDK API to use (optional). This is the minimum API your app will support.
android.ndk_api = 26

# (bool) Use --private data storage (True) or --dir public storage (False)
#android.private_storage = True

# (str) Android NDK directory (if empty, it will be automatically downloaded.)
android.ndk_path = /opt/android/android-ndk

# (str) Android SDK directory (if empty, it will be automatically downloaded.)
android.sdk_path = /opt/android/android-sdk

# (bool) If True, then skip trying to update the Android sdk
# This can be useful to avoid excess Internet downloads or save time
# when an update is due and you just want to test/build your package
# note(ghost43): probably needed for reproducibility. versions pinned in Dockerfile.
android.skip_update = True

# (bool) If True, then automatically accept SDK license
# agreements. This is intended for automation only. If set to False,
# the default, you will be shown the license when first running
# buildozer.
android.accept_sdk_license = True

# (str) Android entry point, default is ok for Kivy-based app
#android.entrypoint = org.renpy.android.PythonActivity

# (list) List of Java .jar files to add to the libs so that pyjnius can access
# their classes. Don't add jars that you do not need, since extra jars can slow
# down the build process. Allows wildcards matching, for example:
# OUYA-ODK/libs/*.jar
#android.add_jars = foo.jar,bar.jar,path/to/more/*.jar

# Platurum (BR-20): the p4a dist is named after package.name (Electrum for test builds, wallet for release builds,
# see contrib/android/make_apk.sh), and Qt installs its jars into libs_collections/<dist>
android.add_jars = .buildozer/android/platform/*/build/libs_collections/%(package.name)s/jar/*.jar


# (list) List of Java files to add to the android project (can be java or a
# directory containing the files)
android.add_src = electrum/gui/qml/java_classes/

# (bool) Enable AndroidX support. We don't use any androidx packages, keep it
# disabled so gradle fails the build if one gets pulled in.
android.enable_androidx = False

android.add_activities = org.electrum.biometry.BiometricActivity

# (list) Put these files or directories in the apk res directory.
# The option may be used in three ways, the value may contain one or zero ':'
# Some examples:
# 1) A file to add to resources, legal resource names contain ['a-z','0-9','_']
# android.add_resources = my_icons/all-inclusive.png:drawable/all_inclusive.png
# 2) A directory, here  'legal_icons' must contain resources of one kind
# android.add_resources = legal_icons:drawable
# 3) A directory, here 'legal_resources' must contain one or more directories,
# each of a resource kind:  drawable, xml, etc...
# android.add_resources = legal_resources
android.add_resources = contrib/android/res_platurum/drawable:drawable

# (str) python-for-android branch to use, if not master, useful to try
# not yet merged features.
#android.branch = master

# (str) OUYA Console category. Should be one of GAME or APP
# If you leave this blank, OUYA support will not be enabled
#android.ouya.category = GAME

# (str) Filename of OUYA Console icon. It must be a 732x412 png image.
#android.ouya.icon.filename = %(source.dir)s/data/ouya_icon.png

# (str) XML file to include as an intent filters in <activity> tag
android.manifest.intent_filters = contrib/android/bitcoin_intent.xml

# (str) launchMode to set for the main activity
android.manifest.launch_mode = singleTask

# (list) Android additional libraries to copy into libs/armeabi
#android.add_libs_armeabi = lib/android/*.so

# (bool) Indicate whether the screen should stay on
# Don't forget to add the WAKE_LOCK permission if you set this to True
#android.wakelock = False

# (str) The Android arch to build for, choices: armeabi-v7a, arm64-v8a, x86, x86_64
# note: can be overwritten by APP_ANDROID_ARCH env var
#android.arch = armeabi-v7a

# (int) overrides automatic versionCode computation (used in build.gradle)
# this is not the same as app version and should only be edited if you know what you're doing
# android.numeric_version = 1

# (list) Android application meta-data to set (key=value format)
#android.meta_data =

# (list) Android library project to add (will be added in the
# project.properties automatically.)
#android.library_references =

android.whitelist = lib-dynload/_csv.so

# (bool) enables Android auto backup feature (Android API >=23)
android.allow_backup = False

# (str) The format used to package the app for release mode (aab or apk or aar).
android.release_artifact = apk

# (str) The format used to package the app for debug mode (apk or aar).
android.debug_artifact = apk

#
# Python for android (p4a) specific
#

# (str) python-for-android git clone directory (if empty, it will be automatically cloned from github)
p4a.source_dir = /opt/python-for-android

# (str) The directory in which python-for-android should look for your own build recipes (if any)
p4a.local_recipes = %(source.dir)s/contrib/android/p4a_recipes/

# (str) Filename to the hook for p4a
# note: declares our services in the manifest
p4a.hook = %(source.dir)s/contrib/android/p4a_hook.py

# (str) Bootstrap to use for android builds
p4a.bootstrap = qt6

# (int) port number to specify an explicit --port= p4a argument (eg for bootstrap flask)
#p4a.port =

# (str) extra command line arguments to pass when invoking pythonforandroid.toolchain
# --no-optimize-python: keep asserts, don't byte-compile with -OO
# --skip-prebuilt: always build recipes from their pinned sources. Otherwise p4a first asks pip
#   for a wheel and installs that instead, without checking a hash:
#   https://github.com/kivy/python-for-android/blob/9562d1b4f306d0af1e76991c711114010dea4152/pythonforandroid/recipe.py#L1381-L1386
p4a.extra_args = --no-optimize-python --skip-prebuilt


#
# iOS specific
#

# (str) Name of the certificate to use for signing the debug version
# Get a list of available identities: buildozer ios list_identities
#ios.codesign.debug = "iPhone Developer: <lastname> <firstname> (<hexstring>)"

# (str) Name of the certificate to use for signing the release version
#ios.codesign.release = %(ios.codesign.debug)s



[buildozer]

# (int) Log level (0 = error only, 1 = info, 2 = debug (with command output))
log_level = 2

# (str) Path to build output (i.e. .apk, .ipa) storage
bin_dir = ./dist


# -----------------------------------------------------------------------------
# List as sections
#
# You can define all the "list" as [section:key].
# Each line will be considered as a option to the list.
# Let's take [app] / source.exclude_patterns.
# Instead of doing:
#
#     [app]
#     source.exclude_patterns = license,data/audio/*.wav,data/images/original/*
#
# This can be translated into:
#
#     [app:source.exclude_patterns]
#     license
#     data/audio/*.wav
#     data/images/original/*
#

# -----------------------------------------------------------------------------
# Profiles
#
# You can extend section / key with a profile
# For example, you want to deploy a demo version of your application without
# HD content. You could first change the title to add "(demo)" in the name
# and extend the excluded directories to remove the HD content.
#
#     [app@demo]
#     title = My Application (demo)
#
#     [app:source.exclude_patterns@demo]
#     images/hd/*
#
# Then, invoke the command line with the "demo" profile:
#
#     buildozer --profile demo android debug
