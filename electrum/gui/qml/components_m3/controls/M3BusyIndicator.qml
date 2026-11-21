import QtQuick
import QtQuick.Controls.impl

// The waiting indicator of the Material 3 GUI: the knot of the Platurum mark (BR-89). Every place that waits shows
// this one control where Qt's ring (BusyIndicator) stood; the place says when it waits (`running`), as it did.
//
// The box and the knot. The control takes the box the place gives it (60 x 60 when the place gives none: the box of
// Qt's ring, so no layout moves). The knot is drawn in the largest square that fits in the box, in its middle: the
// square is the 240 field of the brand's drawing, the knot itself is five sixths of it wide and sits in it as the
// brand placed it. A knot narrower than 32 (a square under 38.4) is drawn with the thin drawing of the brand
// (knot-small), a wider one with the master.
//
// Three animations, chosen by `variant` (the owner compares them and keeps one):
//   '1'  - the knot turns clockwise around its centre of symmetry; two strands in m3.primary, strand c amber, as
//          the mark is coloured;
//   '2a' - the knot stands still; the three strands light amber one after another, a -> b -> c (the default: the
//          only one that keeps the mark's rules - never turned, coloured only by whole strands);
//   '2b' - the knot stands still; an amber band travels along the ribbon a -> b -> c and passes under another
//          strand wherever the ribbon does.
// Colours: the strands in m3.primary, what is lit in m3.markAmber. On a coloured container the place says `mono`
// and gives `color`: the whole knot is drawn in that one colour and the motion is shown by brightness (what is lit
// is full, the rest dimmed; the turning knot of '1' is not dimmed, its motion is seen without).
//
// `phase` (0..1) is the place in the cycle: the angle of '1' is 360 * phase; in '2a' strand a is lit over the first
// third, b over the second, c over the last (each fades in over the first `_fade` of its third while the one before
// fades out); in '2b' the head of the band is at `phase` of the ribbon's length, counted from the crossing where
// strand a comes out from under strand b, and the band is `_bandLength` of the ribbon long behind it.
// A timer moves `phase` by the clock, and it runs only while the knot can be seen: the place waits (`running`), the
// control is visible (itself and everything it is in) and the app is the active one. `animating` tells whether it
// runs. Not running, the control shows nothing and keeps its box, as Qt's ring does.
// `paused` holds the picture at the `phase` given (for a still picture; the cells use it).
// Why a timer and not an animation of Qt: while any animation runs, Qt draws the whole window anew at every frame of
// the screen, whether anything changed or not (Qt's ring did). The timer asks for a new picture `_frame` ms after
// the last one, and in '2a' only while a strand fades: between two fades nothing is drawn at all.
Item {
    id: root

    property bool running: true
    property string variant: '2a'
    property bool mono: false
    property color color: m3.primary

    property real phase: 0
    property bool paused: false
    readonly property bool animating: ticker.running

    implicitWidth: 60
    implicitHeight: 60

    // the side of the square of the knot, and which drawing is shown in it
    readonly property real side: Math.max(0, Math.min(width, height))
    readonly property string drawing: side * 200 / 240 < 32 ? 'small' : 'regular'

    // the length of one cycle, ms
    readonly property int period: variant === '1' ? 2400 : variant === '2b' ? 2000 : 1500
    // the time between two pictures of a knot in motion, ms
    readonly property int _frame: 33
    readonly property real _fade: 0.2
    readonly property real _bandLength: 0.2
    // the brightness of what is not lit when the knot has one colour
    readonly property real _dimmed: 0.38

    readonly property var _files: ({
        'regular': [Qt.resolvedUrl('../../../icons/platurum_knot_a.svg'),
                    Qt.resolvedUrl('../../../icons/platurum_knot_b.svg'),
                    Qt.resolvedUrl('../../../icons/platurum_knot_c.svg')],
        'small': [Qt.resolvedUrl('../../../icons/platurum_knot_small_a.svg'),
                  Qt.resolvedUrl('../../../icons/platurum_knot_small_b.svg'),
                  Qt.resolvedUrl('../../../icons/platurum_knot_small_c.svg')]
    })
    readonly property var _knot: _knots[drawing]

    // --- the geometry of the knot: written by contrib/platurum/make_icons.py from the brand's drawings; do not edit
    readonly property var _knots: ({
        'regular': {
            centre: [120, 128.11],
            ribbon: 32,
            strands: [
                'M111.67,142.47C108.37,137.74 105.54,132.72 103.15,127.48C100.83,122.37 98.96,117.06 97.63,111.6C96.34,106.37 95.54,101.02 95.32,95.64C95.11,90.68 95.38,85.7 96.26,80.81C97.03,76.54 98.25,72.35 100.05,68.39C101.52,65.18 103.36,62.14 105.69,59.47C107.47,57.44 109.51,55.64 111.86,54.29C113.65,53.26 115.59,52.52 117.63,52.19C119.46,51.9 121.33,51.95 123.15,52.34C125.23,52.79 127.2,53.66 128.99,54.81C131.35,56.32 133.38,58.27 135.13,60.45C137.43,63.32 139.25,66.53 140.66,69.93C146.95,71.02 153.21,72.31 159.32,74.16C165.03,75.88 170.61,78 176.02,80.49C175.32,74.81 174.15,69.19 172.4,63.74C170.76,58.67 168.64,53.76 166,49.13C163.54,44.84 160.64,40.81 157.29,37.17C154.17,33.79 150.67,30.77 146.82,28.23C143.18,25.84 139.27,23.9 135.14,22.5C131.2,21.17 127.09,20.35 122.93,20.09C118.78,19.83 114.6,20.13 110.53,20.97C106.38,21.82 102.37,23.23 98.59,25.11C94.57,27.12 90.84,29.64 87.45,32.58C83.84,35.7 80.64,39.26 77.85,43.14C74.84,47.32 72.34,51.83 70.3,56.56C68.12,61.61 66.48,66.88 65.33,72.26C64.11,77.99 63.45,83.81 63.29,89.66C63.12,95.79 63.5,101.92 64.37,107.99C65.25,114.2 66.65,120.33 68.52,126.32C70.43,132.44 72.82,138.4 75.65,144.16C78.49,149.93 81.81,155.44 85.49,160.72C90.58,158.41 95.65,156.02 100.2,152.76C104.39,149.76 108.21,146.29 111.67,142.47Z',
                'M111.73,113.72C117.47,113.22 123.24,113.29 128.97,113.84C134.56,114.38 140.09,115.42 145.48,116.99C150.66,118.49 155.69,120.47 160.46,122.97C164.87,125.27 169.04,128 172.83,131.2C176.15,134.01 179.17,137.16 181.69,140.69C183.74,143.57 185.45,146.69 186.6,150.04C187.47,152.6 188.01,155.27 188,157.97C188,160.03 187.67,162.09 186.93,164.02C186.27,165.75 185.29,167.35 184.05,168.72C182.62,170.31 180.88,171.57 178.98,172.55C176.5,173.84 173.79,174.62 171.03,175.04C167.39,175.6 163.7,175.58 160.06,175.1C155.96,180 151.72,184.77 147.07,189.14C142.72,193.23 138.1,197 133.23,200.44C138.5,202.67 143.95,204.47 149.55,205.68C154.76,206.8 160.07,207.42 165.4,207.44C170.35,207.46 175.29,206.96 180.11,205.87C184.61,204.86 188.97,203.34 193.09,201.28C196.98,199.33 200.62,196.91 203.89,194.03C207.01,191.28 209.78,188.13 212.08,184.66C214.39,181.19 216.21,177.43 217.53,173.48C218.86,169.46 219.65,165.29 219.9,161.07C220.18,156.59 219.86,152.09 219.01,147.69C218.11,143 216.63,138.45 214.67,134.1C212.55,129.4 209.89,124.97 206.82,120.84C203.53,116.43 199.79,112.38 195.7,108.69C191.35,104.78 186.64,101.29 181.65,98.22C176.43,95.01 170.93,92.27 165.24,89.99C159.42,87.65 153.41,85.8 147.3,84.43C141.04,83.02 134.68,82.1 128.28,81.68C121.86,81.26 115.43,81.37 109.02,81.92C108.47,87.49 108.01,93.07 108.55,98.64C109.05,103.76 110.16,108.81 111.73,113.72Z',
                'M136.6,128.15C134.16,133.37 131.22,138.33 127.87,143.02C124.61,147.59 120.94,151.86 116.89,155.74C113,159.47 108.77,162.84 104.22,165.72C100.03,168.39 95.58,170.63 90.91,172.32C86.82,173.79 82.58,174.83 78.26,175.25C74.74,175.58 71.18,175.51 67.71,174.82C65.06,174.3 62.48,173.43 60.14,172.07C58.36,171.04 56.74,169.72 55.44,168.12C54.26,166.68 53.37,165.04 52.8,163.27C52.15,161.24 51.92,159.1 52.02,156.97C52.15,154.18 52.83,151.44 53.84,148.84C55.17,145.41 57.04,142.23 59.28,139.31C57.08,133.31 55.07,127.25 53.61,121.03C52.25,115.23 51.29,109.34 50.75,103.4C46.18,106.85 41.89,110.67 38.05,114.92C34.48,118.87 31.29,123.16 28.6,127.76C26.11,132.04 24.07,136.56 22.6,141.29C21.23,145.69 20.36,150.23 20.09,154.82C19.84,159.17 20.11,163.53 20.97,167.8C21.79,171.89 23.13,175.85 24.99,179.58C26.84,183.31 29.18,186.78 31.95,189.89C34.76,193.05 37.98,195.82 41.51,198.15C45.25,200.63 49.3,202.6 53.54,204.07C58.05,205.63 62.74,206.62 67.48,207.1C72.61,207.62 77.77,207.53 82.89,206.93C88.35,206.29 93.73,205.08 98.97,203.38C104.53,201.57 109.91,199.23 115.06,196.45C120.45,193.53 125.57,190.14 130.4,186.35C135.33,182.48 139.93,178.2 144.18,173.59C148.53,168.88 152.5,163.83 156.07,158.5C159.65,153.15 162.76,147.52 165.49,141.69C160.95,138.44 156.34,135.25 151.25,132.94C146.56,130.8 141.63,129.24 136.6,128.15Z',
            ],
            line: [
                159.9, 105.1, 160.5, 98.6, 160.7, 92.1, 160.5, 85.5, 159.7, 79.1, 158.3, 72.7, 156.4, 66.4,
                153.9, 60.4, 150.7, 54.7, 146.8, 49.5, 142.2, 44.8, 137, 40.9, 131.1, 38.1, 124.8, 36.4,
                118.3, 36, 111.9, 37.1, 105.8, 39.4, 100.2, 42.8, 95.3, 47.1, 91.1, 52.1, 87.6, 57.6,
                84.7, 63.5, 82.5, 69.6, 80.9, 75.9, 79.9, 82.4, 79.3, 88.9, 79.3, 95.4, 79.7, 101.9,
                80.6, 108.4, 81.9, 114.8, 83.7, 121.1, 85.8, 127.3, 88.2, 133.3, 91.1, 139.2, 94.3, 144.9,
                97.8, 150.4, 101.6, 155.7, 105.8, 160.7, 110.2, 165.5, 115, 170, 120, 174.2, 125.3, 178,
                130.8, 181.4, 136.6, 184.4, 142.6, 187, 148.9, 189, 155.2, 190.5, 161.7, 191.3, 168.2, 191.4,
                174.7, 190.6, 181, 189, 187, 186.4, 192.4, 182.8, 197, 178.2, 200.6, 172.7, 202.9, 166.6,
                203.9, 160.2, 203.7, 153.6, 202.5, 147.2, 200.3, 141.1, 197.3, 135.3, 193.6, 129.9, 189.4, 124.9,
                184.7, 120.3, 179.7, 116.2, 174.3, 112.5, 168.7, 109.2, 162.8, 106.3, 156.7, 103.9, 150.6, 101.8,
                144.2, 100.1, 137.8, 98.9, 131.4, 98, 124.8, 97.5, 118.3, 97.4, 111.8, 97.7, 105.3, 98.4,
                98.9, 99.5, 92.5, 100.9, 86.2, 102.8, 80.1, 105.1, 74.2, 107.8, 68.4, 110.8, 62.9, 114.4,
                57.7, 118.3, 52.8, 122.6, 48.4, 127.4, 44.4, 132.6, 41.1, 138.2, 38.5, 144.2, 36.7, 150.5,
                36, 157, 36.4, 163.5, 38.1, 169.8, 41.1, 175.6, 45.2, 180.7, 50.3, 184.8, 56, 187.9,
                62.2, 190, 68.6, 191.1, 75.1, 191.4, 81.7, 191, 88.1, 189.8, 94.4, 188, 100.5, 185.7,
                106.4, 182.9, 112, 179.7, 117.5, 176.1, 122.6, 172.1, 127.5, 167.7, 132.1, 163.1, 136.4, 158.2,
                140.4, 153, 144.1, 147.6, 147.4, 142, 150.4, 136.2, 153.1, 130.2, 155.4, 124.1, 157.3, 117.9,
                158.8, 111.5,
            ]
        },
        'small': {
            centre: [120, 128.5],
            ribbon: 24,
            strands: [
                'M106.98,145.69C103.65,140.85 100.76,135.74 98.3,130.41C95.87,125.17 93.88,119.73 92.4,114.14C90.96,108.74 89.99,103.22 89.56,97.64C89.16,92.41 89.23,87.14 89.87,81.93C90.45,77.2 91.49,72.53 93.11,68.05C94.51,64.17 96.32,60.45 98.65,57.05C100.57,54.24 102.83,51.67 105.47,49.53C107.62,47.79 110,46.35 112.59,45.38C114.83,44.53 117.19,44.05 119.58,44C121.94,43.96 124.28,44.33 126.52,45.07C129.1,45.92 131.5,47.23 133.67,48.86C136.31,50.85 138.6,53.27 140.56,55.94C142.97,59.21 144.89,62.8 146.38,66.58C151.31,67.72 156.25,68.81 161.1,70.25C165.22,71.48 169.29,72.9 173.28,74.5C172.29,68.79 170.79,63.17 168.67,57.77C166.72,52.83 164.28,48.09 161.29,43.69C158.53,39.62 155.32,35.88 151.65,32.6C148.28,29.59 144.55,27 140.52,24.96C136.7,23.03 132.63,21.62 128.43,20.81C124.36,20.02 120.2,19.81 116.07,20.17C111.88,20.55 107.76,21.52 103.83,23.03C99.72,24.61 95.86,26.77 92.31,29.38C88.47,32.21 85.04,35.54 82.02,39.24C78.76,43.24 76.01,47.64 73.75,52.28C71.29,57.32 69.42,62.62 68.06,68.05C66.62,73.86 65.77,79.8 65.45,85.78C65.12,92.05 65.37,98.35 66.14,104.59C66.94,111.04 68.29,117.41 70.14,123.64C72.03,130 74.43,136.2 77.31,142.18C80.21,148.2 83.62,153.94 87.41,159.44C91.16,157.45 94.91,155.44 98.36,152.97C101.42,150.78 104.29,148.33 106.98,145.69Z',
                'M111.63,108.63C117.48,108.16 123.35,108.22 129.19,108.74C134.95,109.26 140.65,110.26 146.23,111.77C151.63,113.23 156.9,115.15 161.94,117.56C166.68,119.83 171.2,122.53 175.39,125.68C179.2,128.55 182.72,131.79 185.8,135.43C188.46,138.58 190.77,142.02 192.55,145.73C194.02,148.8 195.12,152.04 195.65,155.4C196.08,158.13 196.14,160.91 195.69,163.64C195.3,166 194.54,168.28 193.38,170.38C192.25,172.45 190.75,174.29 188.99,175.86C186.97,177.67 184.63,179.09 182.13,180.15C179.09,181.45 175.85,182.22 172.56,182.59C168.52,183.03 164.45,182.9 160.43,182.31C156.98,186 153.56,189.73 149.89,193.21C146.77,196.17 143.5,198.98 140.12,201.64C145.57,203.63 151.18,205.14 156.92,206.01C162.17,206.79 167.5,207.05 172.8,206.66C177.7,206.3 182.55,205.39 187.23,203.86C191.52,202.44 195.63,200.51 199.41,198.03C202.99,195.69 206.24,192.88 209.04,189.65C211.76,186.51 214.03,183.02 215.77,179.26C217.55,175.44 218.76,171.39 219.42,167.23C220.1,162.88 220.17,158.46 219.68,154.08C219.16,149.34 217.98,144.7 216.29,140.24C214.46,135.41 212.02,130.83 209.13,126.55C206,121.9 202.35,117.63 198.31,113.74C194.01,109.59 189.29,105.88 184.27,102.62C179,99.19 173.43,96.26 167.64,93.81C161.65,91.28 155.46,89.26 149.14,87.75C142.68,86.2 136.11,85.19 129.49,84.69C122.83,84.19 116.15,84.27 109.5,84.81C109.35,89.05 109.21,93.3 109.62,97.52C109.99,101.27 110.68,104.98 111.63,108.63Z',
                'M141.4,131.18C138.88,136.48 135.89,141.54 132.51,146.34C129.18,151.06 125.46,155.5 121.37,159.58C117.41,163.53 113.11,167.13 108.5,170.29C104.17,173.25 99.57,175.82 94.74,177.88C90.35,179.74 85.79,181.17 81.09,182.01C77.04,182.74 72.91,183.03 68.8,182.71C65.41,182.45 62.05,181.78 58.88,180.56C56.3,179.57 53.86,178.23 51.72,176.47C49.87,174.96 48.28,173.15 47.04,171.11C45.82,169.09 44.96,166.87 44.48,164.56C43.93,161.91 43.87,159.18 44.2,156.48C44.6,153.19 45.55,150 46.88,146.97C48.51,143.25 50.66,139.79 53.18,136.61C51.71,131.77 50.19,126.95 49.01,122.03C48.01,117.84 47.21,113.61 46.6,109.35C42.15,113.07 38.03,117.18 34.42,121.72C31.11,125.87 28.22,130.36 25.91,135.14C23.77,139.57 22.13,144.22 21.12,149.04C20.2,153.46 19.82,157.99 20.08,162.5C20.32,166.77 21.13,170.99 22.52,175.04C23.88,178.96 25.77,182.67 28.15,186.06C30.57,189.51 33.48,192.59 36.75,195.23C40.17,198 43.97,200.27 48,202.03C52.37,203.95 56.98,205.25 61.69,206.02C66.79,206.84 71.97,207.02 77.12,206.66C82.71,206.27 88.24,205.25 93.62,203.7C99.37,202.05 104.94,199.81 110.27,197.1C115.88,194.25 121.2,190.88 126.22,187.1C131.41,183.18 136.25,178.82 140.72,174.11C145.29,169.29 149.45,164.11 153.19,158.62C156.96,153.11 160.23,147.28 163.09,141.25C159.49,139 155.88,136.75 152.01,135C148.58,133.45 145.03,132.19 141.4,131.18Z',
            ],
            line: [
                161.8, 104.4, 162.5, 97.6, 162.7, 90.7, 162.4, 83.9, 161.6, 77.1, 160.2, 70.4, 158.1, 63.9,
                155.5, 57.6, 152.1, 51.6, 148.1, 46.1, 143.3, 41.2, 137.8, 37.2, 131.7, 34.2, 125.1, 32.4,
                118.2, 32.1, 111.5, 33.1, 105.1, 35.6, 99.3, 39.1, 94.1, 43.7, 89.7, 48.9, 86, 54.6,
                83.1, 60.8, 80.7, 67.2, 79, 73.8, 77.9, 80.6, 77.4, 87.4, 77.4, 94.3, 77.8, 101.1,
                78.8, 107.9, 80.1, 114.6, 81.9, 121.2, 84.1, 127.6, 86.7, 134, 89.7, 140.1, 93, 146.1,
                96.7, 151.9, 100.7, 157.4, 105.1, 162.7, 109.8, 167.7, 114.7, 172.4, 120, 176.7, 125.5, 180.7,
                131.4, 184.4, 137.4, 187.5, 143.7, 190.2, 150.2, 192.3, 156.9, 193.8, 163.7, 194.7, 170.5, 194.8,
                177.3, 194, 183.9, 192.3, 190.2, 189.6, 195.9, 185.8, 200.7, 180.9, 204.4, 175.2, 206.8, 168.8,
                207.9, 162.1, 207.7, 155.2, 206.4, 148.5, 204.1, 142.1, 200.9, 136, 197.1, 130.4, 192.7, 125.1,
                187.8, 120.4, 182.5, 116, 176.9, 112.1, 171, 108.7, 164.8, 105.7, 158.5, 103.1, 152, 100.9,
                145.4, 99.2, 138.7, 97.9, 131.9, 97, 125.1, 96.4, 118.2, 96.3, 111.4, 96.7, 104.6, 97.4,
                97.9, 98.5, 91.2, 100, 84.6, 102, 78.2, 104.4, 72, 107.2, 65.9, 110.4, 60.2, 114.1,
                54.7, 118.2, 49.6, 122.8, 45, 127.8, 40.8, 133.2, 37.3, 139.1, 34.6, 145.4, 32.8, 152,
                32, 158.8, 32.5, 165.6, 34.2, 172.2, 37.4, 178.2, 41.7, 183.5, 47, 187.9, 53, 191.1,
                59.4, 193.3, 66.2, 194.5, 73, 194.8, 79.8, 194.3, 86.6, 193.1, 93.1, 191.3, 99.5, 188.9,
                105.7, 185.9, 111.7, 182.5, 117.3, 178.7, 122.7, 174.5, 127.9, 170, 132.7, 165.1, 137.2, 160,
                141.4, 154.6, 145.2, 148.9, 148.7, 143, 151.9, 137, 154.7, 130.7, 157.1, 124.3, 159.1, 117.8,
                160.6, 111.1,
            ]
        },
    })
    // --- end of the geometry of the knot

    // how much strand `index` (0, 1, 2: a, b, c) is lit at `phase`, 0..1
    function _lit(index, variant, phase, mono) {
        if (variant === '1')
            return index === 2 && !mono ? 1 : 0
        if (variant !== '2a')
            return 0
        var u = (3 * (phase - Math.floor(phase)) - index + 3) % 3
        if (u < _fade)
            return u / _fade
        if (u < 1)
            return 1
        if (u < 1 + _fade)
            return 1 - (u - 1) / _fade
        return 0
    }

    // ms until the picture changes next: one frame while something moves; in '2a', once a strand is fully lit,
    // the rest of its third
    function _untilNextPicture() {
        if (variant !== '2a')
            return _frame
        var u = 3 * (phase - Math.floor(phase)) % 1
        return u < _fade ? _frame : Math.max(_frame, Math.ceil((1 - u) * period / 3))
    }
    onVariantChanged: {
        if (ticker.running) {
            ticker.interval = _frame
            ticker.restart()
        }
    }

    Timer {
        id: ticker

        // when `phase` was last moved, ms of the clock; 0: not since the timer started
        property real last: 0

        interval: root._frame
        repeat: true
        running: root.running && root.visible && !root.paused && Application.state === Qt.ApplicationActive
        onRunningChanged: last = 0
        onTriggered: {
            var now = Date.now()
            var phase = root.phase + (last > 0 ? now - last : interval) / root.period
            root.phase = phase - Math.floor(phase)
            last = now
            interval = root._untilNextPicture()
        }
    }

    // one strand: its picture in one colour, as large as the square (Qt draws an SVG for the density of the screen
    // at the size asked for)
    component Strand: IconImage {
        width: root.side
        height: root.side
        sourceSize.width: root.side
        sourceSize.height: root.side
    }

    // The knot is made only while the place waits: a control that does not run holds no picture and no item of its
    // own, and shows nothing.
    Loader {
        id: knot

        readonly property real _density: Screen.devicePixelRatio
        active: root.running
        width: root.side
        height: root.side
        // on whole pixels of the screen
        x: Math.round((root.width - width) / 2 * _density) / _density
        y: Math.round((root.height - height) / 2 * _density) / _density

        sourceComponent: Item {
            transform: Rotation {
                origin.x: root._knot.centre[0] * root.side / 240
                origin.y: root._knot.centre[1] * root.side / 240
                angle: root.variant === '1' ? 360 * root.phase : 0
            }

            Repeater {
                model: 3

                Item {
                    id: strand
                    required property int index
                    readonly property real lit: root._lit(index, root.variant, root.phase, root.mono)

                    Strand {
                        source: root._files[root.drawing][strand.index]
                        color: root.mono ? root.color : m3.primary
                        opacity: root.mono && root.variant !== '1' ? root._dimmed : 1
                    }
                    // the same strand lit, over it
                    Strand {
                        visible: strand.lit > 0
                        opacity: strand.lit
                        source: root._files[root.drawing][strand.index]
                        color: root.mono ? root.color : m3.markAmber
                    }
                }
            }

            // The band of '2b': the part of the ribbon's centreline between the tail and the head of the band, drawn
            // as wide as the ribbon. Every strand owns a third of the line, from the crossing it comes out of to the
            // crossing it dives under; the part of the band on a strand's third is cut by the outline of that strand:
            // the band has the strand's own edges and ends and is not drawn where the ribbon runs under another one.
            // The canvas exists only for '2b': the other animations draw nothing with it.
            Loader {
                anchors.fill: parent
                active: root.variant === '2b'

                sourceComponent: Canvas {
                    readonly property color ink: root.mono ? root.color : m3.markAmber
                    readonly property real head: root.phase - Math.floor(root.phase)
                    readonly property var shape: root._knot

                    onHeadChanged: requestPaint()
                    onInkChanged: requestPaint()
                    onShapeChanged: requestPaint()
                    onWidthChanged: requestPaint()
                    onHeightChanged: requestPaint()

                    onPaint: {
                        var ctx = getContext('2d')
                        ctx.reset()
                        var line = shape.line, count = line.length / 2
                        ctx.scale(width / 240, height / 240)
                        ctx.strokeStyle = ink
                        ctx.lineWidth = shape.ribbon + 4  // the outline of the strand cuts it to the ribbon's width
                        ctx.lineCap = 'butt'
                        ctx.lineJoin = 'miter'
                        for (var strand = 0; strand < 3; strand++) {
                            // the band may lie over the start of the line: looked at as it is, and one turn further
                            for (var turn = 0; turn < 2; turn++) {
                                var from = Math.max(head - root._bandLength + turn, strand / 3) * count
                                var to = Math.min(head + turn, (strand + 1) / 3) * count
                                if (to <= from)
                                    continue
                                ctx.save()
                                ctx.beginPath()
                                ctx.path = shape.strands[strand]
                                ctx.clip()
                                ctx.beginPath()
                                var first = Math.floor(from), last = Math.ceil(to)
                                for (var i = first; i <= last; i++) {
                                    // the ends of the band lie between two points of the line
                                    var at = Math.max(from, Math.min(to, i)), lower = Math.floor(at), k = at - lower
                                    var p = 2 * (lower % count), q = 2 * ((lower + 1) % count)
                                    var x = line[p] + k * (line[q] - line[p])
                                    var y = line[p + 1] + k * (line[q + 1] - line[p + 1])
                                    if (i === first)
                                        ctx.moveTo(x, y)
                                    else
                                        ctx.lineTo(x, y)
                                }
                                ctx.stroke()
                                ctx.restore()
                            }
                        }
                    }
                }
            }
        }
    }
}
