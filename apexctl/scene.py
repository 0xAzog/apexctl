"""Arrière-plan 3D : un clavier TKL modélisé ici, qui tourne et porte les couleurs du moment.

OpenGL 3.3 par Qt, sans dépendance de plus. Si la carte graphique ne suit pas, la fenêtre garde un fond uni.
"""

from __future__ import annotations

import logging
import math
import os
import struct
import time

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor, QFont, QImage, QMatrix4x4, QOffscreenSurface, QOpenGLContext, QPainter, QSurfaceFormat, QVector2D, QVector3D,
)
from PySide6.QtOpenGL import (
    QOpenGLBuffer, QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat, QOpenGLShader, QOpenGLShaderProgram,
    QOpenGLTexture, QOpenGLVertexArrayObject,
)
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from .keys import layout

W, D = 18.25, 6.25  # clavier en largeurs de touche
CAP, METAL, PLATE, SCREEN, FLOOR = range(5)
ROW_TOP = {0.0: 0.86, 1.25: 0.86, 2.25: 0.80, 3.25: 0.75, 4.25: 0.75, 5.25: 0.79}
FLOATS = 10  # position, normale, uv, numéro de touche, matière

VERTEX = """#version 330 core
layout(location=0) in vec3 pos; layout(location=1) in vec3 nrm; layout(location=2) in vec2 uv;
layout(location=3) in float key; layout(location=4) in float mat;
uniform mat4 view_proj; uniform mat4 model; uniform sampler2D leds;
out vec3 world; out vec3 local; out vec3 normal; out vec2 tex; flat out vec3 led; flat out int kind;
void main() {
  vec4 l = key < 0.0 ? vec4(0.0) : texelFetch(leds, ivec2(int(key + 0.5), 0), 0);
  led = pow(l.rgb, vec3(2.2)); kind = int(mat + 0.5); tex = uv;
  vec3 p = pos;
  if (kind == 0) p.y -= (1.0 - l.a) * 0.34;
  local = p; vec4 w = kind == 4 ? vec4(p, 1.0) : model * vec4(p, 1.0);
  world = w.xyz; normal = kind == 4 ? nrm : mat3(model) * nrm;
  gl_Position = view_proj * w;
}"""

FRAGMENT = """#version 330 core
in vec3 world; in vec3 local; in vec3 normal; in vec2 tex; flat in vec3 led; flat in int kind;
uniform vec3 eye; uniform sampler2D labels; uniform sampler2D glow; uniform sampler2D screen;
uniform sampler2D wash; uniform mat4 inv_model; uniform float power;
out vec4 color;
// studio : deux boîtes à lumière et un liseré, sur fond noir
float softbox(vec3 r, vec3 dir, float size, float edge) {
  return smoothstep(size - edge, size + edge, dot(normalize(r), normalize(dir)));
}
vec3 studio(vec3 r, float rough) {
  float e = 0.03 + rough * 0.45;
  vec3 c = vec3(0.030, 0.034, 0.045) * (0.5 + 0.5 * r.y);
  c += vec3(1.00, 0.97, 0.93) * 1.7 * softbox(r, vec3(-0.55, 0.75, 0.45), 0.86, e);
  c += vec3(0.62, 0.74, 1.00) * 1.1 * softbox(r, vec3(0.85, 0.42, -0.45), 0.84, e);
  c += vec3(0.80, 0.86, 1.00) * 0.5 * smoothstep(0.10 + e, 0.0, abs(r.y - 0.22)) * smoothstep(0.1, -0.8, r.z);
  return c;
}
vec3 ledmap(vec2 p) { return pow(texture(glow, clamp(p, vec2(0.02), vec2(0.98))).rgb, vec3(2.2)); }
vec3 washed(vec2 p) { return pow(texture(wash, clamp(p, vec2(0.06, 0.17), vec2(0.94, 0.83))).rgb, vec3(2.2)); }
void main() {
  vec3 n = normalize(normal), v = normalize(eye - world), r = reflect(-v, n);
  float f = pow(1.0 - max(dot(n, v), 0.0), 5.0);
  float key_light = max(dot(n, normalize(vec3(-0.5, 0.9, 0.5))), 0.0);
  float fill = max(dot(n, normalize(vec3(0.8, 0.4, -0.4))), 0.0);
  vec2 at = local.xz / vec2(18.25, 6.25) + 0.5;
  if (kind == 0) {
    vec3 base = vec3(0.020, 0.022, 0.028);
    float low = smoothstep(0.58, 0.10, local.y);
    vec3 c = base * (0.25 + 1.6 * key_light + 0.5 * fill) + studio(r, 0.65) * (0.035 + 0.30 * f) * (1.0 - low);
    c += led * low * 0.85 * power;
    c += ledmap(at) * 0.10 * low * power;
    float top = smoothstep(0.75, 0.95, normalize((inv_model * vec4(n, 0.0)).xyz).y);
    float ink = texture(labels, tex).r * top;
    c = mix(c, led * 2.3 * power + vec3(0.09), ink);
    color = vec4(c, 1.0);
  } else if (kind == 1) {
    vec3 base = vec3(0.050, 0.054, 0.066);
    vec3 c = base * (0.15 + 0.9 * key_light + 0.4 * fill) + studio(r, 0.22) * (0.16 + 0.6 * f);
    float rim = smoothstep(0.55, 0.0, max(abs(local.x) - 9.12, abs(local.z) - 3.12)) * step(0.0, local.y);
    c += washed(at) * rim * 0.24 * power;
    color = vec4(c, 1.0);
  } else if (kind == 2) {
    color = vec4(vec3(0.006) + ledmap(at) * 0.95 * power, 1.0);
  } else if (kind == 3) {
    float px = texture(screen, tex).r;
    vec2 cell = fract(tex * vec2(128.0, 40.0));
    float dot_ = smoothstep(0.0, 0.18, min(min(cell.x, 1.0 - cell.x), min(cell.y, 1.0 - cell.y)) + 0.06);
    color = vec4(vec3(0.004) + studio(r, 0.02) * (0.03 + 0.5 * f) + vec3(0.86, 0.94, 1.0) * px * dot_ * 1.5, 1.0);
  } else {
    vec3 l = (inv_model * vec4(world, 1.0)).xyz;
    vec2 q = l.xz / vec2(18.25, 6.25) + 0.5;
    float d = length(max(abs(l.xz) - vec2(9.2, 3.2), 0.0));
    vec3 c = vec3(0.020, 0.023, 0.031) * exp(-dot(world.xz, world.xz) * 0.0022);
    c *= mix(0.15, 1.0, smoothstep(0.0, 3.2, d));
    c += washed(q) * (exp(-d * 0.85) * 0.42 + exp(-d * 0.26) * 0.09) * power;
    color = vec4(c, 1.0);
  }
}"""

QUAD = """#version 330 core
out vec2 at;
void main() {
  vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); at = p; gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0); }"""

BLUR = """#version 330 core
in vec2 at; out vec4 color; uniform sampler2D source; uniform vec2 dir; uniform float cut;
void main() {
  float w[5] = float[](0.2270, 0.1945, 0.1216, 0.0540, 0.0162);
  vec3 c = vec3(0.0);
  for (int i = -4; i <= 4; i++) {
    vec3 s = texture(source, at + dir * float(i) * 1.4).rgb;
    c += min(max(s - cut, 0.0), 6.0) * w[abs(i)];
  }
  color = vec4(c, 1.0);
}"""

FINAL = """#version 330 core
in vec2 at; out vec4 color; uniform sampler2D source; uniform sampler2D bloom; uniform sampler2D bloom2;
uniform float light; uniform float shade; uniform float soft; uniform vec2 size;
float noise(vec2 p) { return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715)))); }
void main() {
  vec3 c = texture(source, at).rgb + texture(bloom, at).rgb * 0.55 + texture(bloom2, at).rgb * 0.75;
  vec3 far = texture(bloom, at).rgb * 0.35 + texture(bloom2, at).rgb * 0.65;  // arrière-plan hors de la mise au point
  c = mix(c, far, soft);
  vec2 q = at - 0.5;
  c *= (1.0 - dot(q, q) * 0.9) * light;
  c *= 1.0 - shade * smoothstep(0.55, 0.0, at.y);
  c = c * (2.51 * c + 0.03) / (c * (2.43 * c + 0.59) + 0.14);
  c = pow(clamp(c, 0.0, 1.0), vec3(1.0 / 2.2));
  color = vec4(c + (noise(at * size) - 0.5) / 160.0, 1.0);
}"""


# --- modèle ---------------------------------------------------------------------------------------------
class Mesh:
    def __init__(self) -> None:
        self.data: list[float] = []

    def tri(self, a, b, c, key: float, mat: int) -> None:
        for p, n, uv in (a, b, c):
            self.data += (*p, *n, *uv, key, mat)

    def quad(self, a, b, c, d, key: float, mat: int) -> None:
        self.tri(a, b, c, key, mat)
        self.tri(a, c, d, key, mat)


def outline(corners, inset: float, radius: float, steps: int = 4):
    """Contour arrondi d'un polygone à angles droits, rétréci de `inset` : [(x, z, nx, nz)], sens constant."""
    out, n = [], len(corners)
    for i in range(n):
        (px, pz), (cx, cz), (qx, qz) = corners[i - 1], corners[i], corners[(i + 1) % n]
        a, b = (cx - px, cz - pz), (qx - cx, qz - cz)
        la, lb = math.hypot(*a), math.hypot(*b)
        n1, n2 = (a[1] / la, -a[0] / la), (b[1] / lb, -b[0] / lb)  # normales sortantes
        convex = a[0] * b[1] - a[1] * b[0] > 0
        r = radius if convex else radius * 0.6
        s = 1 if convex else -1
        ox, oz = cx - (n1[0] + n2[0]) * inset, cz - (n1[1] + n2[1]) * inset
        mx, mz = ox - s * (n1[0] + n2[0]) * r, oz - s * (n1[1] + n2[1]) * r
        for k in range(steps + 1):
            t = math.pi / 2 * k / steps
            nx = n1[0] * math.cos(t) + n2[0] * math.sin(t)
            nz = n1[1] * math.cos(t) + n2[1] * math.sin(t)
            out.append((mx + s * nx * r, mz + s * nz * r, nx, nz))
    return out


def loft(mesh: Mesh, corners, rings, centre, key: float, mat: int, steps: int = 4) -> None:
    """Empile des contours. `rings` : (hauteur, retrait, rayon, pente de la normale vers le haut)."""
    def uv(x, z):
        return x / W + 0.5, z / D + 0.5
    levels = []
    for y, inset, radius, up in rings:
        side = math.sqrt(max(0.0, 1 - up * up))
        levels.append([((x, y, z), (nx * side, up, nz * side), uv(x, z)) for x, z, nx, nz in
                       outline(corners, inset, radius, steps)])
    n = len(levels[0])
    for low, high in zip(levels, levels[1:], strict=False):
        for i in range(n):
            j = (i + 1) % n
            mesh.quad(low[i], low[j], high[j], high[i], key, mat)
    y = rings[-1][0]
    mid = ((centre[0], y, centre[1]), (0.0, 1.0, 0.0), uv(*centre))
    last = [(p, (0.0, 1.0, 0.0), t) for p, _, t in levels[-1]]
    for i in range(n):
        mesh.tri(last[i], last[(i + 1) % n], mid, key, mat)


def box(x0, z0, x1, z1):
    return [(x0, z0), (x1, z0), (x1, z1), (x0, z1)]


def build(name: str) -> tuple[bytes, list[int]]:
    """Sommets du clavier et ordre des touches (numéro -> usage HID)."""
    m, order = Mesh(), []
    keys = layout(name)[1]
    for i, k in enumerate(keys):
        order.append(k.hid)
        x, z = k.x - W / 2, k.y - D / 2
        if k.hid == 0x28 and k.h == 2:
            corners = [(x, z), (x + 1.5, z), (x + 1.5, z + 2), (x + 0.25, z + 2), (x + 0.25, z + 1), (x, z + 1)]
            centre = (x + 0.9, z + 0.5)
        else:
            corners, centre = box(x, z, x + k.w, z + k.h), (x + k.w / 2, z + k.h / 2)
        h = ROW_TOP.get(k.y, 0.78)
        loft(m, corners, ((0.10, 0.035, 0.07, 0.05), (h - 0.10, 0.115, 0.12, 0.10), (h - 0.035, 0.135, 0.12, 0.45),
                          (h, 0.175, 0.10, 0.92)), centre, i, CAP)
    # châssis : fond, flancs chanfreinés, dessus évidé sous les touches
    e = 0.42
    loft(m, box(-W / 2 - e, -D / 2 - e, W / 2 + e, D / 2 + e),
         ((-0.95, 0.30, 0.45, -0.5), (-0.70, 0.04, 0.50, 0.0), (0.16, 0.0, 0.50, 0.0), (0.26, 0.035, 0.48, 0.6),
          (0.30, 0.10, 0.44, 0.98)), (0, 0), -1, METAL, 8)
    y = 0.305  # plaque lumineuse posée sur le dessus, sous les touches
    zones = [(0, 0, 1, 1), (2, 0, 4, 1), (6.5, 0, 4, 1), (11, 0, 4, 1), (0, 1.25, 15, 5), (15.25, 1.25, 3, 2),
             (15.25, 5.25, 3, 1), (16.25, 4.25, 1, 1)]
    for x, z, w, d in zones:
        x, z = x - W / 2, z - D / 2
        loft(m, box(x, z, x + w, z + d), ((y - 0.01, -0.03, 0.1, 0.9), (y, -0.03, 0.1, 1.0)), (x + w / 2, z + d / 2),
             -1, PLATE, 3)
    # écran et molette
    x, z, y = 15.3 - W / 2, 0.05 - D / 2, 0.40
    loft(m, box(x, z, x + 2.1, z + 0.9), ((0.28, 0.0, 0.12, 0.0), (y - 0.03, 0.0, 0.12, 0.3), (y, 0.03, 0.1, 0.95)),
         (x + 1.05, z + 0.45), -1, METAL)
    a, b, c, d = x + 0.12, z + 0.16, x + 1.98, z + 0.74
    up = (0.0, 1.0, 0.0)
    m.quad(((a, y + 0.004, b), up, (0, 0)), ((c, y + 0.004, b), up, (1, 0)), ((c, y + 0.004, d), up, (1, 1)),
           ((a, y + 0.004, d), up, (0, 1)), -1, SCREEN)
    cx, cz = 17.85 - W / 2, 0.5 - D / 2
    loft(m, box(cx - 0.38, cz - 0.38, cx + 0.38, cz + 0.38),
         ((0.28, 0.0, 0.379, 0.0), (0.72, 0.02, 0.355, 0.05), (0.78, 0.07, 0.30, 0.8)), (cx, cz), -1, METAL, 10)
    s, f = 60.0, -1.02
    m.quad(((-s, f, -s), up, (0, 0)), ((s, f, -s), up, (1, 0)), ((s, f, s), up, (1, 1)), ((-s, f, s), up, (0, 1)),
           -1, FLOOR)
    return struct.pack(f"{len(m.data)}f", *m.data), order


def legends(name: str, family: str) -> QImage:
    """Marquages de toutes les touches, vus de dessus."""
    u = 112
    im = QImage(round(W * u), round(D * u), QImage.Format_RGBA8888)
    im.fill(QColor("#000000"))
    _, keys, names = layout(name)
    p = QPainter(im)
    p.setRenderHint(QPainter.TextAntialiasing)
    p.setPen(QColor("#ffffff"))
    for k in keys:
        text = names.get(k.hid, "")
        f = QFont(family)
        f.setWeight(QFont.DemiBold)
        f.setPixelSize(round(u * (0.34 if len(text) <= 2 else 0.20)))
        p.setFont(f)
        stem = 0.25 if k.hid == 0x28 and k.h == 2 else 0
        r = QRectF((k.x + stem) * u, k.y * u, (k.w - stem) * u, k.h * u)
        if k.hid == 0x2C:
            p.fillRect(QRectF(r.center().x() - 0.7 * u, r.center().y() - 2, 1.4 * u, 5), QColor("#ffffff"))
        p.drawText(r, Qt.AlignCenter, text)
    p.end()
    return im


# --- mise en scène ---------------------------------------------------------------------------------------
class Pose:
    """Cadrage : élévation (degrés), distance, décalage du clavier à l'écran, lumière, assombrissement du bas, balancement
    au lieu d'un tour complet, flou."""

    def __init__(self, pitch=28.0, dist=27.0, x=0.0, y=0.0, light=1.0, shade=0.0, sway=0.0, soft=0.0) -> None:
        self.v = [pitch, dist, x, y, light, shade, sway, soft]

    def toward(self, other: Pose, f: float) -> None:
        self.v = [a + (b - a) * f for a, b in zip(self.v, other.v, strict=True)]


def surface_format() -> QSurfaceFormat:
    f = QSurfaceFormat()
    f.setVersion(3, 3)
    f.setProfile(QSurfaceFormat.CoreProfile)
    f.setDepthBufferSize(24)
    f.setSwapInterval(1)
    return f


def available() -> bool:
    """La machine sait-elle afficher la scène ? À demander avant de créer le composant."""
    try:
        surface, context = QOffscreenSurface(), QOpenGLContext()
        surface.setFormat(surface_format())
        surface.create()
        context.setFormat(surface_format())
        if not (context.create() and context.makeCurrent(surface) and context.format().version() >= (3, 3)):
            return False
        renderer = str(context.functions().glGetString(0x1F01))
        context.doneCurrent()
        # Sans carte graphique, le processeur ferait tout le calcul : trop lourd pour un décor.
        return "llvmpipe" not in renderer or "APEXCTL_3D" in os.environ
    except Exception:
        logging.exception("OpenGL indisponible")
        return False


GL_DEPTH_TEST, GL_COLOR, GL_DEPTH, GL_TRIANGLES, GL_TEXTURE_2D, GL_TEXTURE0, GL_FLOAT = \
    0x0B71, 0x4000, 0x0100, 0x0004, 0x0DE1, 0x84C0, 0x1406
HALF_FLOAT = 0x881A


class Scene(QOpenGLWidget):
    """`colors` : usage HID -> (r, v, b). `depth` : usage HID -> enfoncement en dixièmes de mm."""

    def __init__(self, parent=None, layout_name: str = "azerty") -> None:
        super().__init__(parent)
        self.setFormat(surface_format())
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.failed = False
        self.refresh = None  # appelé avant chaque image pour mettre couleurs et écran à jour
        self.colors: dict[int, tuple[int, int, int]] = {}
        self.depth: dict[int, float] = {}
        self.oled: QImage | None = None
        self.pose, self.goal = Pose(light=0.0, dist=34), Pose()
        self.angle, self.speed = -0.5, 0.16
        self._layout, self._next_layout = "", layout_name
        self._last = time.monotonic()
        self._targets: list[QOpenGLFramebufferObject] = []
        self._size = QSize()
        self._textures: dict[str, QOpenGLTexture] = {}
        self._oled_key = None
        self.timer = QTimer(self, interval=16)
        self.timer.timeout.connect(self.update)
        self.timer.start()

    def set_layout(self, name: str) -> None:
        self._next_layout = name

    def aim(self, pose: Pose, fps: int) -> None:
        self.goal = pose
        self.timer.setInterval(round(1000 / fps))

    # --- OpenGL -----------------------------------------------------------------------------------
    def _program(self, vertex: str, fragment: str) -> QOpenGLShaderProgram:
        p = QOpenGLShaderProgram(self)
        for kind, source in ((QOpenGLShader.Vertex, vertex), (QOpenGLShader.Fragment, fragment)):
            if not p.addShaderFromSourceCode(kind, source):
                raise RuntimeError(p.log())
        if not p.link():
            raise RuntimeError(p.log())
        return p

    def initializeGL(self) -> None:
        try:
            self.gl = self.context().functions()
            self.model = self._program(VERTEX, FRAGMENT)
            self.blur = self._program(QUAD, BLUR)
            self.final = self._program(QUAD, FINAL)
            self.vao, self.empty = QOpenGLVertexArrayObject(self), QOpenGLVertexArrayObject(self)
            self.vao.create()
            self.empty.create()
            self.vbo = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
            self.vbo.create()
            self._layout, self._size, self._oled_key = "", QSize(), None
            self._textures, self._targets = {}, []
            self.context().aboutToBeDestroyed.connect(self._cleanup)
        except Exception:
            self._fail()

    def _fail(self) -> None:
        logging.exception("Arrière-plan 3D désactivé")
        self.failed = True
        self.timer.stop()
        QTimer.singleShot(0, self.hide)

    def shutdown(self) -> None:
        """À appeler avant de fermer la fenêtre, tant que le contexte graphique existe."""
        self.timer.stop()
        self.failed = True
        if self.context():
            self._cleanup()

    def _cleanup(self) -> None:
        if not self._textures:
            return
        self.makeCurrent()
        for t in self._textures.values():
            t.destroy()
        self._textures, self._targets = {}, []
        self.doneCurrent()

    def _load(self) -> None:
        data, self._order = build(self._next_layout)
        self._layout = self._next_layout
        self._count = len(data) // (4 * FLOATS)
        self.vao.bind()
        self.vbo.bind()
        self.vbo.allocate(data, len(data))
        self.model.bind()
        for at, offset, size in ((0, 0, 3), (1, 3, 3), (2, 6, 2), (3, 8, 1), (4, 9, 1)):
            self.model.enableAttributeArray(at)
            self.model.setAttributeBuffer(at, GL_FLOAT, offset * 4, size, FLOATS * 4)
        self.vao.release()
        self._texture("labels", legends(self._layout, self.font().family()), mip=True)

    def _texture(self, name: str, image: QImage, mip: bool = False, smooth: bool = True) -> None:
        if name in self._textures:
            self._textures[name].destroy()
        t = QOpenGLTexture(image, QOpenGLTexture.GenerateMipMaps if mip else QOpenGLTexture.DontGenerateMipMaps)
        near, linear = QOpenGLTexture.Nearest, QOpenGLTexture.Linear
        t.setMinificationFilter(QOpenGLTexture.LinearMipMapLinear if mip else linear if smooth else near)
        t.setMagnificationFilter(linear if smooth else near)
        if mip:
            t.setMaximumAnisotropy(8)
        t.setWrapMode(QOpenGLTexture.ClampToEdge)
        self._textures[name] = t

    def _light_textures(self) -> None:
        """Couleur et enfoncement de chaque touche, puis carte floue de la lumière sous les touches."""
        n = len(self._order)
        keys = layout(self._layout)[1]
        line = QImage(n, 1, QImage.Format_RGBA8888)
        field = QImage(73, 25, QImage.Format_RGBA8888)
        field.fill(QColor("#000000"))
        p = QPainter(field)
        p.setRenderHint(QPainter.Antialiasing)
        for i, k in enumerate(keys):
            c = self.colors.get(k.hid, (0, 0, 0))
            line.setPixelColor(i, 0, QColor(*c, 255 - round(min(40, self.depth.get(k.hid, 0)) * 6.3)))
            p.fillRect(QRectF(k.x * 4, k.y * 4, k.w * 4, k.h * 4), QColor(*c))
        p.end()
        self._texture("leds", line, smooth=False)
        self._texture("glow", field)
        self._texture("wash", field.scaled(8, 3, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))

    def _resize(self) -> None:
        size = self.size() * self.devicePixelRatioF()
        if size == self._size or size.isEmpty():
            return
        self._size = size
        many = QOpenGLFramebufferObjectFormat()
        many.setSamples(4)
        many.setAttachment(QOpenGLFramebufferObject.Depth)
        many.setInternalTextureFormat(HALF_FLOAT)
        flat = QOpenGLFramebufferObjectFormat()
        flat.setInternalTextureFormat(HALF_FLOAT)
        small, tiny = size / 3, size / 9
        self._targets = [QOpenGLFramebufferObject(size, many), QOpenGLFramebufferObject(size, flat)]
        self._targets += [QOpenGLFramebufferObject(s, flat) for s in (small, small, tiny, tiny)]
        for t in self._targets[1:]:
            self.gl.glBindTexture(GL_TEXTURE_2D, t.texture())
            for name, value in ((0x2801, 0x2601), (0x2800, 0x2601), (0x2802, 0x812F), (0x2803, 0x812F)):
                self.gl.glTexParameteri(GL_TEXTURE_2D, name, value)

    def _use(self, unit: int, name: str, program: QOpenGLShaderProgram, texture=None) -> None:
        self.gl.glActiveTexture(GL_TEXTURE0 + unit)
        if texture is None:
            self._textures[name].bind()
        else:
            self.gl.glBindTexture(GL_TEXTURE_2D, texture)
        program.setUniformValue1i(program.uniformLocation(name), unit)

    def paintGL(self) -> None:
        if self.failed:
            return
        try:
            self._paint()
        except Exception:
            self._fail()

    def _camera(self) -> tuple[QMatrix4x4, QMatrix4x4, QVector3D]:
        now = time.monotonic()
        dt, self._last = min(0.1, now - self._last), now
        self.pose.toward(self.goal, 1 - math.exp(-dt * 2.6))
        self.angle += dt * self.speed * 2
        pitch, dist, x, y, _, _, sway, _ = self.pose.v
        turn = self.angle - 0.62 * math.sin(self.angle)  # ralentit quand le clavier est de face
        full = math.degrees(turn) % 360
        full -= 360 * (full > 180)
        yaw = full * (1 - sway) + 24 * math.sin(self.angle) * sway
        model = QMatrix4x4()
        model.rotate(yaw, 0, 1, 0)
        model.rotate(3.2, 1, 0, 0)
        a = math.radians(pitch)
        eye = QVector3D(0, math.sin(a) * dist, math.cos(a) * dist)
        ratio = self._size.width() / max(1, self._size.height())
        proj = QMatrix4x4()
        shift = QMatrix4x4()
        shift.translate(x, y, 0)
        proj.perspective(33 if ratio >= 1.5 else 33 * 1.5 / ratio, ratio, 1.0, 200.0)
        view = QMatrix4x4()
        view.lookAt(eye, QVector3D(0, 0, 0), QVector3D(0, 1, 0))
        return shift * proj * view, model, eye

    def _paint(self) -> None:
        if self.refresh:
            self.refresh()
        gl, screen = self.gl, self.defaultFramebufferObject()
        if self._layout != self._next_layout:
            self._load()
        self._resize()
        self._light_textures()
        key = self.oled.cacheKey() if self.oled else 0
        if key != self._oled_key or "screen" not in self._textures:
            self._oled_key = key
            blank = QImage(128, 40, QImage.Format_RGBA8888)
            blank.fill(QColor("#000000"))
            self._texture("screen", self.oled.convertToFormat(QImage.Format_RGBA8888) if self.oled else blank)
        view, model, eye = self._camera()
        raw, scene, a, b, c, d = self._targets

        raw.bind()
        gl.glViewport(0, 0, raw.width(), raw.height())
        gl.glDisable(0x0BE2)
        gl.glEnable(GL_DEPTH_TEST)
        gl.glDepthMask(1)
        gl.glClearColor(0.0, 0.0, 0.0, 1.0)
        gl.glClear(GL_COLOR | GL_DEPTH)
        p = self.model
        p.bind()
        for name, value in (("view_proj", view), ("model", model), ("inv_model", model.inverted()[0]), ("eye", eye)):
            p.setUniformValue(p.uniformLocation(name), value)
        p.setUniformValue1f(p.uniformLocation("power"), 1.0)
        for unit, name in enumerate(("leds", "labels", "glow", "screen", "wash")):
            self._use(unit, name, p)
        self.vao.bind()
        gl.glDrawArrays(GL_TRIANGLES, 0, self._count)
        self.vao.release()
        gl.glDisable(GL_DEPTH_TEST)
        QOpenGLFramebufferObject.blitFramebuffer(scene, raw)

        self.empty.bind()
        p = self.blur
        p.bind()
        for source, target, across, cut in ((scene, a, 1, 0.55 * (1 - self.pose.v[7])), (a, b, 0, 0.0), (b, c, 1, 0.0), (c, d, 0, 0.0)):
            target.bind()
            gl.glViewport(0, 0, target.width(), target.height())
            self._use(0, "source", p, source.texture())
            step = QVector2D(1 / target.width(), 0) if across else QVector2D(0, 1 / target.height())
            p.setUniformValue(p.uniformLocation("dir"), step)
            p.setUniformValue1f(p.uniformLocation("cut"), cut)
            gl.glDrawArrays(GL_TRIANGLES, 0, 3)

        gl.glBindFramebuffer(0x8D40, screen)
        gl.glViewport(0, 0, self._size.width(), self._size.height())
        p = self.final
        p.bind()
        for unit, (name, t) in enumerate((("source", scene), ("bloom", b), ("bloom2", d))):
            self._use(unit, name, p, t.texture())
        p.setUniformValue1f(p.uniformLocation("light"), self.pose.v[4])
        p.setUniformValue1f(p.uniformLocation("shade"), self.pose.v[5])
        p.setUniformValue1f(p.uniformLocation("soft"), self.pose.v[7])
        p.setUniformValue(p.uniformLocation("size"), QVector2D(self._size.width(), self._size.height()))
        gl.glDrawArrays(GL_TRIANGLES, 0, 3)
        self.empty.release()
        p.release()
        gl.glActiveTexture(GL_TEXTURE0)
