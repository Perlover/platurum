#version 440

// The travelling band of the waiting indicator of the Material 3 GUI
// (electrum/gui/qml/components_m3/controls/M3BusyIndicator.qml): which part of the knot's ribbon is lit.
//
// The centreline of the ribbon is the trefoil of the brand's generator, x = sin t + 2 sin 2t, y = cos t - 2 cos 2t,
// scaled and placed by `shape`. Each strand of the knot owns a third of the line (a third of a turn of t): from the
// crossing where it comes out from under another strand to the crossing where it dives under the next. For a pixel
// of a strand the nearest point of that strand's third is looked for (eleven points along the third, then three
// steps of Newton's method); the place of the pixel along the ribbon is the length of the line from START to that
// point (the speed along the line is sqrt(17 + 8 cos 3t): its integral, written as a Fourier series), in laps. The
// pixel is lit when its place lies between the tail and the head of the band. Where a strand is comes from the
// alpha of its picture, so the band has the strand's own edges and slanted ends, and is not drawn where the ribbon
// runs under another strand.
//
// What moves the band. The item this shader draws is TURNED by a RotationAnimator, which Qt runs on the thread that
// draws and which touches nothing but the item's place in the scene; the shader reads how far the item is turned
// from how the item's own coordinates change from one pixel of the screen to the next, takes that turn (a whole
// turn is a lap) as the place of the head, and draws the knot as if the item were not turned: the knot stands
// still and the band travels. (An animator that hands the shader a number directly - UniformAnimator - reaches
// into the item itself from the drawing thread, and a place that goes away while it runs can crash the app.)
//
// The constants below are checked by contrib/platurum/make_icons.py against the brand's drawings before it bakes
// this file (Qt loads only the baked form, M3BusyIndicatorBand.frag.qsb): START and the direction the ribbon runs
// in, and the series of the length. Baked for the kinds of GLSL Qt's own vertex shader of ShaderEffect is baked for
// ("100 es", 120, 150): a fragment shader of another kind does not link with it (seen on Android with "300 es").

layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;

layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float phase;    // the place of the head of the band along the ribbon while the item is not turned, laps
    float span;     // the length of the band, laps
    vec4 ink;       // the colour of the band (Qt hands a colour over multiplied by its alpha)
    vec4 shape;     // x, y: the centre of the knot; z: one unit of the formula; all three in sides of the item
};
layout(binding = 1) uniform sampler2D strandA;
layout(binding = 2) uniform sampler2D strandB;
layout(binding = 3) uniform sampler2D strandC;

// a third of a turn of t, and a whole turn
const float THIRD = 2.0943951023931953;
const float TURN = 6.283185307179586;
// t of the crossing where strand a comes out from under strand b: cos t = -1/4, and a third of a turn on. From
// there the ribbon runs a -> b -> c DOWN in t.
const float START = 3.9178716843301707;
// the length of the line from t = 0: MEAN * t + B1 sin 3t + B2 sin 6t + B3 sin 9t + B4 sin 12t; one lap is LAP long
const float MEAN = 4.062748051411039;
const float B1 = 0.3307084130146613;
const float B2 = -0.010252280968392464;
const float B3 = 0.0008509114243138677;
const float B4 = -0.00009947328193517264;
const float LAP = 25.526998863398333;

float along(float t)
{
    return MEAN * t + B1 * sin(3.0 * t) + B2 * sin(6.0 * t) + B3 * sin(9.0 * t) + B4 * sin(12.0 * t);
}

// how much the point q (in units of the formula) of the strand whose third of the line is t = lo .. lo + THIRD is
// lit, 0..1, with the head of the band at `head` (laps) and the ends of the band smoothed over `edge` (laps)
float lit(vec2 q, float lo, float head, float edge)
{
    float best = 1.0e9;
    float t = lo;
    for (int i = 0; i <= 10; ++i) {
        float ti = lo + THIRD * float(i) / 10.0;
        float s = sin(ti);
        float c = cos(ti);
        // sin t + 2 sin 2t, cos t - 2 cos 2t
        vec2 d = vec2(s + 4.0 * s * c, c - 2.0 + 4.0 * s * s) - q;
        float dd = dot(d, d);
        if (dd < best) {
            best = dd;
            t = ti;
        }
    }
    for (int i = 0; i < 3; ++i) {
        float s = sin(t);
        float c = cos(t);
        float s2 = 2.0 * s * c;
        float c2 = 1.0 - 2.0 * s * s;
        vec2 d = vec2(s + 2.0 * s2, c - 2.0 * c2) - q;
        vec2 d1 = vec2(c + 4.0 * c2, -s + 4.0 * s2);
        vec2 d2 = vec2(-s - 8.0 * s2, -c + 8.0 * c2);
        t = clamp(t - dot(d, d1) / (dot(d1, d1) + dot(d, d2)), lo, lo + THIRD);
    }
    float place = (along(START) - along(t)) / LAP;
    // how far behind the head the point is; counted so that the break of the count lies opposite the band
    float rest = 0.5 * (1.0 - span);
    float behind = fract(head - place + rest) - rest;
    return clamp(behind / edge + 0.5, 0.0, 1.0) * clamp((span - behind) / edge + 0.5, 0.0, 1.0);
}

void main()
{
    // One pixel of the screen to the right is this far in the item's own coordinates: as long as a pixel is in
    // sides of the item, and turned back by the angle the item is turned by (clockwise, as Qt turns).
    vec2 across = dFdx(qt_TexCoord0);
    float pixel = length(across);
    float co = across.x / pixel;
    float si = -across.y / pixel;
    // where this pixel would be in the item if the item were not turned (it turns about its middle)
    vec2 d = qt_TexCoord0 - vec2(0.5);
    vec2 at = vec2(0.5) + vec2(co * d.x - si * d.y, si * d.x + co * d.y);
    // How far the item is turned. By the one-argument arc tangent, on the side where it is steady: the two-argument
    // one is not to be trusted where the sine is nought - for an item that is not turned at all Android's emulator
    // (its software GPU) answered half a turn, and the band stood half a lap from its place.
    float turned;
    if (abs(co) >= abs(si))
        turned = atan(si / co) + (co < 0.0 ? 0.5 * TURN : 0.0);
    else
        turned = (si > 0.0 ? 0.25 * TURN : -0.25 * TURN) - atan(co / si);
    float head = phase + turned / TURN;
    // one pixel of the screen along the ribbon, laps
    float edge = pixel / (LAP * shape.z);

    vec2 q = (at - shape.xy) / shape.z;
    float a = texture(strandA, at).a;
    float b = texture(strandB, at).a;
    float c = texture(strandC, at).a;
    float light = 0.0;
    if (a > 0.0)
        light += a * lit(q, START - THIRD, head, edge);
    if (b > 0.0)
        light += b * lit(q, START - 2.0 * THIRD, head, edge);
    if (c > 0.0)
        light += c * lit(q, START - 3.0 * THIRD, head, edge);
    fragColor = ink * (min(light, 1.0) * qt_Opacity);
}
