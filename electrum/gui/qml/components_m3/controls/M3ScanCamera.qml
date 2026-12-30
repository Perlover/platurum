import QtQuick
import QtMultimedia

// The camera of a computer: its picture and what M3ScanDesk has to know about it. The only file of the scanner of a
// computer that needs QtMultimedia: M3ScanDesk loads it by its URL, so a program without that module still has the field.
// `active`: the camera is wanted; `cameras`: what is plugged in now, [{ text, value }] for M3OptionsDialog; `chosen`: the
// value of the camera asked for ('': the default one of the system; also when the one asked for is unplugged);
// `picture`: there is an image of the camera to look at; frame(): one more has come; failed(): the camera said it does
// not work (it is taken, or broken). It may also say nothing and give no frames: M3ScanDesk waits for frame().
Item {
    id: root

    property bool active: false
    property string chosen: ''
    readonly property var cameras: {
        var found = []
        for (var device of mediaDevices.videoInputs)
            found.push({ text: device.description, value: String(device.id) })
        return found
    }
    // the value of the camera that is used
    readonly property string current: String(camera.cameraDevice.id)
    property bool picture: false
    readonly property var videoSink: output.videoSink

    signal frame()
    signal failed()

    onActiveChanged: picture = false
    onCurrentChanged: picture = false

    VideoOutput {
        id: output
        anchors.fill: parent
        fillMode: VideoOutput.PreserveAspectCrop
        visible: root.picture
    }

    Connections {
        target: output.videoSink
        // (a camera that stops sends a frame of no size)
        function onVideoFrameChanged() {
            if (!root.active || output.videoSink.videoSize.width <= 0)
                return
            root.picture = true
            root.frame()
        }
    }

    MediaDevices {
        id: mediaDevices
    }

    Camera {
        id: camera
        cameraDevice: {
            for (var device of mediaDevices.videoInputs) {
                if (String(device.id) === root.chosen)
                    return device
            }
            return mediaDevices.defaultVideoInput
        }
        active: root.active
        onErrorOccurred: root.failed()
    }

    CaptureSession {
        videoOutput: output
        camera: camera
    }
}
