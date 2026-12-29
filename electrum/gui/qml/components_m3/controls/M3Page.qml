import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material

// Base of every Material 3 page (and of the root of the stack): a light or dark Material 3
// "island" inside the dark application window. Standard Qt controls inside pick up the colors.
Page {
    id: root

    readonly property bool m3Page: true
    // color of the strip under the Android navigation bar (drawn by main.qml, its only owner)
    property color navigationBarBackgroundColor: m3.surface

    // Platurum (BR-715): the page's part that takes the free height (its Flickable, its list), when the page keeps
    // something below it: a row of buttons, a card. A child of the column that fills the page. The notice of the window
    // (NotificationPopup) stands above all that is below it. A page that names none has nothing at its bottom: the
    // notice stands at the bottom of the window (tests/qml/test_qml_notice_place.py goes through every page)
    property Item noticeArea: null
    readonly property real bottomRowsHeight: noticeArea ? Math.max(0, height - noticeArea.y - noticeArea.height) : 0

    // the button a page with a field to type into is about («Next», «Pay...»): with the on-screen keyboard open the notice
    // keeps off it as long as there is another place (NotificationPopup._place)
    property Item mainButton: null

    // Platurum on a computer: what a page tells the window around it (its list and its right pane). The page sets the first
    // three for itself, the window reads them; the defaults say «nothing special», and a phone reads none of them.
    // The body of a page that is a list: in a wide window it stands in the pane of lists, taken there by its `parent` and
    // brought back when the window gets narrow. null: the page has none and stays whole
    property Item listBody: null
    // Something was typed or chosen here that is kept nowhere else: the page is not closed without a question. A page with
    // fields binds its own comparison with what they held at first (a pasted text and a moved slider count)
    property bool holdsInput: false
    // Nobody else's action takes the page away — a click in the list, a link from outside: an unfinished or running
    // payment, money still to be claimed. The person can always close it
    property bool stays: false
    // Set by the window, not by the page: the page stands in the right pane because nothing is open there, outside of the
    // stack (so it has no way back), and leaves out its buttons at the bottom
    property bool atRest: false

    // return true when the page consumed the Android back button (see main.qml goBack)
    function handleBack() {
        return false
    }

    padding: 0
    font.pixelSize: m3.textStyle('bodyMedium').size

    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.accent: m3.primary
    Material.primary: m3.primary
    // Material.background/foreground are deliberately not set here: they propagate to children, and a
    // classic island inside an M3 page (Wallet/Channels tab) must get the theme default of the dark
    // theme back, which Qt 6.10 does not allow once an ancestor set an explicit value.

    background: Rectangle {
        color: m3.surface
    }
}
