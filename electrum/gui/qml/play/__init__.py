"""Platurum (BR-260, track cloud-play, plan v2 D1/D2 + edits E1, E3): the code of the build for Google Play — the «cloud» place in the
app's hidden folder of Google Drive. Everything of Google lives in this directory: this package (Python) and java/ (the glue, added to the
APK by contrib/android/make_apk.sh for PLATURUM_VARIANT=play). The build for F-Droid removes the directory; nothing outside names it: the
app finds this package by electrum.gui.qml.install_build_extensions().
"""
from electrum.logging import get_logger

_logger = get_logger(__name__)

JAVA_CLASSES = ('org.electrum.cloud.DriveAuth', 'org.kivy.android.PythonActivity')


def install_build_extension():
    """at app start, on the main thread: installs the Play cloud only in a real Play runtime — Android, jnius importable and both Java
    classes found (looked up here, once: plan v2 E1); otherwise the app keeps NoCloud. Sends nothing, calls no Java method."""
    from electrum import platform
    if not platform.is_android():
        return
    try:
        from jnius import autoclass
    except ImportError:
        _logger.info('cloud: no jnius, no cloud')
        return
    try:
        drive_auth, python_activity = (autoclass(name) for name in JAVA_CLASSES)
    except Exception as e:
        _logger.warning(f'cloud: the Java glue is missing, no cloud: {type(e).__name__}')
        return
    from ..qecloud import set_cloud
    from .cloud import PlayCloud
    from .glue import AndroidGlue
    set_cloud(PlayCloud(AndroidGlue(drive_auth, python_activity)))
    _logger.info('cloud: Google Drive installed')
