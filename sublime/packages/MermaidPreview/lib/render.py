"""Mermaid source to PNG, by one of two renderers chosen in the settings.

mmdr (github.com/1jehuang/mermaid-rs-renderer): native Rust, no browser, a few
hundred milliseconds a call. Its own layout, which is not yet mermaid.js's.

mmdc (github.com/mermaid-js/mermaid-cli): the official renderer, mermaid.js in
headless Chrome, the same pictures as mermaid.live. A second or two a call.

Both draw the diagram at a size the caller asks for: the natural size is asked
first (cached per source, config and renderer), then that size times the zoom,
times two for a retina screen.

Everything here may run off the main thread: it touches no view.
"""

import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from collections import OrderedDict

# Sublime started from the Dock gets launchd's PATH, which has none of these.
_EXTRA_DIRS = [
    "~/.cargo/bin",
    "/opt/homebrew/bin",
    "/usr/local/bin",
    "~/.local/bin",
]

# The longest side of a render, in pixels: past this the PNG gets slow to
# encode and to hand to minihtml as a data URI.
MAX_SIDE = 8000

_TMP = os.path.join(tempfile.gettempdir(), "sublime-mermaid-preview")


class RenderError(Exception):
    """The renderer ran and refused the diagram; the message is its own, for the user."""


class MissingRenderer(Exception):
    """The chosen renderer was not found."""


def _executable(path):
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


def _find(name, configured, extra_dirs):
    if configured:
        path = os.path.expanduser(configured)
        return path if _executable(path) else None
    found = shutil.which(name)
    if found:
        return found
    for folder in extra_dirs:
        for path in sorted(glob.glob(os.path.join(os.path.expanduser(folder), name)), reverse=True):
            if _executable(path):
                return path
    return None


def _run(argv, source=None, timeout=30):
    try:
        proc = subprocess.run(argv, input=source.encode("utf-8") if source is not None else None,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    except FileNotFoundError:
        raise MissingRenderer()
    except subprocess.TimeoutExpired:
        raise RenderError("{} took longer than {} seconds".format(os.path.basename(argv[0]), timeout))
    return proc


def _write_once(name, text):
    os.makedirs(_TMP, exist_ok=True)
    path = os.path.join(_TMP, name)
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    return path


class _Temp(object):
    """A temporary file path in our folder, removed afterwards."""

    def __init__(self, suffix, text=None):
        os.makedirs(_TMP, exist_ok=True)
        fd, self.path = tempfile.mkstemp(suffix=suffix, dir=_TMP)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            if text is not None:
                f.write(text)

    def __enter__(self):
        return self.path

    def __exit__(self, *exc):
        try:
            os.remove(self.path)
        except OSError:
            pass


# --- mmdr -------------------------------------------------------------------

class Mmdr(object):
    name = "mmdr"

    def __init__(self, path):
        self.path = path

    @classmethod
    def find(cls, configured=None):
        path = _find("mmdr", configured, _EXTRA_DIRS)
        return cls(path) if path else None

    def _config(self, config):
        text = json.dumps(config, sort_keys=True)
        return _write_once("mmdr-{}.json".format(hashlib.sha1(text.encode()).hexdigest()[:16]), text)

    def _call(self, args, source):
        proc = _run([self.path, "-i", "-"] + args, source)
        if proc.returncode != 0:
            message = proc.stderr.decode("utf-8", "replace").strip()
            if message.lower().startswith("error:"):
                message = message[len("error:"):].strip()
            raise RenderError(message or "mmdr exited with status {}".format(proc.returncode))
        return proc.stdout

    def natural_size(self, source, config):
        data = json.loads(self._call(["-c", self._config(config), "--size"], source).decode("utf-8"))
        return float(data["width"]), float(data["height"])

    def png(self, source, config, width, height, natural):
        with _Temp(".png") as out:
            self._call(["-c", self._config(config), "-e", "png", "-o", out,
                        "-w", str(width), "-H", str(height)], source)
            with open(out, "rb") as f:
                return f.read()

    def svg(self, source, config):
        return self._call(["-c", self._config(config), "-e", "svg"], source)


# --- mmdc -------------------------------------------------------------------

_NODE_DIRS = ["~/.nvm/versions/node/*/bin", "~/.volta/bin", "~/.local/share/fnm/node-versions/*/installation/bin",
              "/opt/homebrew/bin", "/usr/local/bin"]


def _chrome():
    """A Chrome puppeteer can drive: its own downloads first, then the installed browser."""
    for pattern in ("~/.cache/puppeteer/chrome-headless-shell/*/chrome-headless-shell-*/chrome-headless-shell",
                    "~/.cache/puppeteer/chrome/*/chrome-*/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"):
        found = sorted(glob.glob(os.path.expanduser(pattern)), reverse=True)
        if found:
            return found[0]
    app = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    return app if os.path.exists(app) else None


class Mmdc(object):
    """mermaid-cli: `mmdc` is a node script, so it runs with the node beside it (Sublime's
    PATH may have no node at all)."""
    name = "mmdc"

    def __init__(self, path, chrome=None):
        self.path = path
        node = os.path.join(os.path.dirname(os.path.realpath(path)), "node")
        if not _executable(node):
            node = os.path.join(os.path.dirname(path), "node")
        self.node = node if _executable(node) else (_find("node", None, _NODE_DIRS) or "node")
        self.chrome = chrome or _chrome()

    @classmethod
    def find(cls, configured=None, chrome=None):
        path = _find("mmdc", configured, _NODE_DIRS)
        return cls(path, chrome) if path else None

    def _files(self, config):
        mermaid = dict(config)
        mermaid["theme"] = "base"
        text = json.dumps(mermaid, sort_keys=True)
        cfg = _write_once("mmdc-{}.json".format(hashlib.sha1(text.encode()).hexdigest()[:16]), text)
        args = ["-c", cfg, "-q", "-b", config.get("themeVariables", {}).get("background", "white")]
        if self.chrome:
            puppeteer = json.dumps({"executablePath": self.chrome, "headless": "shell"
                                    if "headless-shell" in self.chrome else True})
            args += ["-p", _write_once("puppeteer-{}.json".format(
                hashlib.sha1(puppeteer.encode()).hexdigest()[:16]), puppeteer)]
        return args

    def _call(self, args, source, out_suffix):
        with _Temp(".mmd", source) as inp, _Temp(out_suffix) as out:
            proc = _run([self.node, self.path, "-i", inp, "-o", out] + args, timeout=60)
            if proc.returncode != 0:
                message = proc.stderr.decode("utf-8", "replace").strip()
                # mermaid's parse errors come wrapped in a stack trace: keep the message
                lines = []
                for line in message.splitlines():
                    if not line.strip() or line.strip().startswith("at ") or "mermaid-cli-intercept" in line:
                        continue
                    lines.append(line[len("Error: "):] if line.startswith("Error: ") else line)
                raise RenderError("\n".join(lines[:8]) or "mmdc exited with status {}".format(proc.returncode))
            with open(out, "rb") as f:
                return f.read()

    def svg(self, source, config):
        return self._call(self._files(config), source, ".svg")

    def natural_size(self, source, config):
        svg = self.svg(source, config).decode("utf-8", "replace")
        box = re.search(r'viewBox="\s*[-\d.]+\s+[-\d.]+\s+([\d.]+)\s+([\d.]+)"', svg)
        if not box:
            raise RenderError("mmdc gave an SVG without a size")
        return float(box.group(1)), float(box.group(2))

    def png(self, source, config, width, height, natural):
        scale = max(0.05, width / max(1.0, natural[0]))
        # mmdc 12 squeezes a wide diagram into an 800px page unless --size names its
        # longest side (its -w/-H are gone); -s then multiplies the pixels
        args = self._files(config) + ["--size", str(int(max(natural)) + 1), "-s", "{:.4f}".format(scale)]
        return self._call(args, source, ".png")


RENDERERS = {"mmdr": Mmdr, "mmdc": Mmdc}


# --- colours -----------------------------------------------------------------

def _rgb(color, default="#808080"):
    color = (color or default).strip()
    if not color.startswith("#") or len(color) not in (4, 7, 9):
        color = default
    if len(color) == 4:
        color = "#" + "".join(c * 2 for c in color[1:])
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def _hex(rgb):
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, int(round(c)))) for c in rgb))


def mix(a, b, amount):
    """`amount` of colour b over colour a (#rrggbb strings)."""
    ra, rb = _rgb(a), _rgb(b)
    return _hex(tuple(ra[i] + (rb[i] - ra[i]) * amount for i in range(3)))


def is_dark(color):
    r, g, b = _rgb(color)
    return (0.299 * r + 0.587 * g + 0.114 * b) < 140


def theme_variables(style, font_family, font_size):
    """Mermaid themeVariables from a view's style(): the scheme's ground, text and blue."""
    bg = (style.get("background") or "#ffffff")[:7]
    fg = (style.get("foreground") or "#000000")[:7]
    accent = (style.get("bluish") or style.get("accent") or style.get("caret") or fg)[:7]
    dark = is_dark(bg)
    node = mix(bg, fg, 0.07 if dark else 0.04)
    return {
        "background": bg,
        "mainBkg": node,
        "primaryColor": node,
        "primaryTextColor": fg,
        "primaryBorderColor": mix(accent, bg, 0.15),
        "secondaryColor": mix(bg, fg, 0.10 if dark else 0.06),
        "secondaryTextColor": fg,
        "secondaryBorderColor": mix(fg, bg, 0.55),
        "tertiaryColor": mix(bg, fg, 0.04 if dark else 0.025),
        "tertiaryTextColor": fg,
        "tertiaryBorderColor": mix(fg, bg, 0.65),
        "lineColor": mix(fg, bg, 0.35),
        "textColor": fg,
        "edgeLabelBackground": bg,
        "clusterBkg": mix(bg, fg, 0.035 if dark else 0.02),
        "clusterBorder": mix(fg, bg, 0.7),
        "titleColor": fg,
        "noteBkgColor": mix(bg, style.get("yellowish") or "#e5c07b", 0.18),
        "noteTextColor": fg,
        "noteBorderColor": mix(style.get("yellowish") or "#e5c07b", bg, 0.3),
        "actorBkg": node,
        "actorBorder": mix(accent, bg, 0.15),
        "actorTextColor": fg,
        "actorLineColor": mix(fg, bg, 0.5),
        "signalColor": mix(fg, bg, 0.2),
        "signalTextColor": fg,
        "labelBoxBkgColor": node,
        "labelTextColor": fg,
        "loopTextColor": fg,
        "fontFamily": font_family,
        "fontSize": font_size,
    }


# --- cache -------------------------------------------------------------------

class Renderer(object):
    """Keeps recent results: natural sizes, and PNGs by renderer, source, config and pixel size."""

    def __init__(self):
        self._lock = threading.Lock()
        self._sizes = OrderedDict()
        self._pngs = OrderedDict()

    def _remember(self, cache, key, value, limit):
        with self._lock:
            cache[key] = value
            cache.move_to_end(key)
            while len(cache) > limit:
                cache.popitem(last=False)

    def _recall(self, cache, key):
        with self._lock:
            value = cache.get(key)
            if value is not None:
                cache.move_to_end(key)
            return value

    @staticmethod
    def _key(backend, source, config):
        digest = hashlib.sha1(json.dumps(config, sort_keys=True).encode("utf-8")).hexdigest()
        return (backend.name, backend.path, hashlib.sha1(source.encode("utf-8")).hexdigest(), digest)

    def natural_size(self, backend, source, config):
        """The diagram's own size in CSS pixels, as (width, height)."""
        key = self._key(backend, source, config)
        size = self._recall(self._sizes, key)
        if size is None:
            size = backend.natural_size(source, config)
            self._remember(self._sizes, key, size, 64)
        return size

    def png(self, backend, source, config, width, height):
        """PNG bytes of the diagram drawn at about width x height pixels."""
        width = max(1, min(MAX_SIDE, int(round(width))))
        height = max(1, min(MAX_SIDE, int(round(height))))
        key = self._key(backend, source, config) + (width, height)
        data = self._recall(self._pngs, key)
        if data is None:
            natural = self.natural_size(backend, source, config)
            data = backend.png(source, config, width, height, natural)
            self._remember(self._pngs, key, data, 12)
        return data

    def svg(self, backend, source, config):
        return backend.svg(source, config)


renderer = Renderer()
