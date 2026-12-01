"""Box art for the game menu (engine --covers, started silently by the window).

For every ROM in rom/ with no picture of the same name (rom/<name>.png, else .jpg, else .jpeg):

1. a game the engine knows (games.GAMES) gets its box straight from the libretro thumbnails when exactly one
   title of its language fits (`direct`): one download, no agent, about a second;
2. else a small and cheap Claude agent (Haiku, web search only) identifies the game from its file name and ROM
   header (official release or ROM hack). It picks the box from the libretro thumbnails (same scan style for
   every game: the engine gives it the real file names close to the ROM's) and may add other direct links.

The engine downloads the links in order, keeps the first real picture and saves it as rom/<name>.png in the
common format (COVER_H pixels high, the box's own proportions within MIN_RATIO..MAX_RATIO). The ROMs are done
WORKERS at a time (the wait is the network and the agent, not this PC); the lists of libretro names are fetched
together first and kept LIST_DAYS days.

When no picture exists (a ROM hack without art), a second call has Claude draw the box as SVG from what was
found (Claude makes no bitmaps); resvg (Rust, resvg_py) renders it to PNG.

Everything (prompts, the agent's answers and costs, every link tried, the choice) goes to runtime/covers.log.
Failed games are not retried for RETRY_HOURS (runtime/covers.json), so no tokens are spent at every launch.
"""
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

import games

ROOT = games.ROOT
ROM_DIR = ROOT / "rom"
RUNTIME = ROOT / "runtime"
LOG = RUNTIME / "covers.log"
MEMO = RUNTIME / "covers.json"
EXTS = (".png", ".jpg", ".jpeg")  # reading order when several exist
ROM_EXTS = (".gb", ".gbc", ".gba", ".nds")
WORKERS = 6     # ROMs done at the same time
LIST_DAYS = 30  # the libretro lists of names are fetched again after that
COVER_H = 512
MIN_RATIO, MAX_RATIO = 0.7, 1.45  # width / height kept (a scan with a wide border is cropped to this)
RETRY_HOURS = 24
MODEL = "haiku"
CREATE_NO_WINDOW = 0x08000000
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ClaudePokemon-covers/1.0"
LIBRETRO = "https://raw.githubusercontent.com/libretro-thumbnails/{repo}/master/Named_Boxarts/{name}.png"
REPOS = {"Game Boy": ["Nintendo_-_Game_Boy", "Nintendo_-_Game_Boy_Color"],
         "Game Boy Color": ["Nintendo_-_Game_Boy_Color", "Nintendo_-_Game_Boy"],
         "Game Boy Advance": ["Nintendo_-_Game_Boy_Advance"],
         "Nintendo DS": ["Nintendo_-_Nintendo_DS"]}


def cover_file(rom: Path):
    """The picture shown for a ROM: same name, png > jpg > jpeg; None when there is none."""
    for ext in EXTS:
        p = rom.with_suffix(ext)
        if p.is_file():
            return p
    return None


_LOCK = threading.Lock()
_MINE = threading.local()  # a worker's own lines: written in one block when its ROM is done


def log(*parts):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(p) for p in parts) + "\n"
    held = getattr(_MINE, "lines", None)
    if held is not None:
        held.append(line)
        return
    RUNTIME.mkdir(exist_ok=True)
    with _LOCK, LOG.open("a", encoding="utf-8") as f:
        f.write(line)


def flush_log():
    lines, _MINE.lines = getattr(_MINE, "lines", None) or [], None
    with _LOCK, LOG.open("a", encoding="utf-8") as f:
        f.writelines(lines)


def _tls():
    """HTTPS checked with the Windows certificate store (Python's own bundle misses some issuers, e.g. GitHub's API)."""
    try:
        import ssl
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        return None


def fetch(url: str, limit=8_000_000) -> bytes:
    parts = urllib.parse.urlsplit(url)
    url = urllib.parse.urlunsplit(parts._replace(path=urllib.parse.quote(urllib.parse.unquote(parts.path))))
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30, context=_tls()) as r:
        return r.read(limit)


# --- what the ROM says about itself -----------------------------------------------------------------

def rom_info(rom: Path) -> dict:
    text = lambda b: re.sub(r"[^\x20-\x7e]", "", b.decode("latin-1")).strip()  # noqa: E731
    if rom.suffix.lower() == ".nds":  # (hundreds of MB: its header says enough)
        with open(rom, "rb") as f:
            data = f.read(0x200)
        info = {"file": rom.name, "size_kb": rom.stat().st_size // 1024, "console": "Nintendo DS",
                "header_title": text(data[0:12]), "game_code": text(data[0x0C:0x10]), "maker": text(data[0x10:0x12])}
        data = b""
    else:
        data = rom.read_bytes()
        info = {"file": rom.name, "size_kb": len(data) // 1024, "crc32": f"{zlib.crc32(data) & 0xffffffff:08X}"}
    if rom.suffix.lower() == ".gba" and len(data) > 0xC0:
        # 4th letter of the game code: region / language (F = France, D = Germany, E = USA, P = Europe...)
        info.update(console="Game Boy Advance", header_title=text(data[0xA0:0xAC]), game_code=text(data[0xAC:0xB0]),
                    maker=text(data[0xB0:0xB2]), version=data[0xBC])
    elif len(data) > 0x150:
        cgb = data[0x143] in (0x80, 0xC0)
        info.update(console="Game Boy Color" if cgb else "Game Boy", header_title=text(data[0x134:0x143 if cgb else 0x144]),
                    region="Japan" if data[0x14A] == 0 else "not Japan", version=data[0x14C])
    for name, g in games.GAMES.items():
        if games.rom_path(name) == rom:
            info["engine_game"] = f"{name} ({g['title']})"
    return info


# --- libretro thumbnails: the real file names ---------------------------------------------------------

def _words(s: str) -> set:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return {w for w in re.split(r"[^a-z0-9]+", s) if len(w) > 1}


_NAMES = {}  # repo -> names, read once per run
_NAME_LOCKS = {}


def libretro_names(repo: str) -> list:
    """Every box-art name of one libretro repository (GitHub tree API: the Named_Boxarts folder alone, a third
    of the whole tree), kept LIST_DAYS days in runtime/; an old list is still used when GitHub does not answer."""
    with _LOCK:
        lock = _NAME_LOCKS.setdefault(repo, threading.Lock())
    with lock:  # (several ROMs ask for the same list at once: fetched once)
        return _libretro_names(repo)


def _libretro_names(repo: str) -> list:
    if repo in _NAMES:
        return _NAMES[repo]
    cache = RUNTIME / f"covers-{repo}.json"
    old = None
    try:
        old = json.loads(cache.read_text(encoding="utf-8"))
        if old and time.time() - cache.stat().st_mtime < LIST_DAYS * 86400:
            _NAMES[repo] = old
            return old
    except (OSError, ValueError):
        pass
    t0 = time.time()
    try:
        api = f"https://api.github.com/repos/libretro-thumbnails/{repo}/git/trees/"
        top = json.loads(fetch(api + "master", 2_000_000))
        sha = next(t["sha"] for t in top.get("tree", []) if t["path"] == "Named_Boxarts")
        tree = json.loads(fetch(api + sha, 30_000_000))
        names = [t["path"][:-4] for t in tree.get("tree", []) if t["path"].endswith(".png")]
        cache.write_text(json.dumps(names), encoding="utf-8")
        log(f"  liste libretro {repo}: {len(names)} noms en {time.time() - t0:.1f} s")
    except Exception as e:  # noqa: BLE001
        log(f"  liste libretro {repo} illisible ({type(e).__name__}: {e})" + (" : ancienne liste gardée" if old else ""))
        names = old or []
    _NAMES[repo] = names
    return names


# --- a game the engine knows: its box without an agent --------------------------------------------------

REGION = {"F": ("(France)",), "E": ("(USA", "(Europe"), "J": ("(Japan)",)}  # the tags of a box in that language
NOT_A_BOX = ("(Beta", "(Proto", "(Demo", "(Kiosk", "(Hack", "(Pirate", "(Unl", "(Sample", "(Aftermarket", "Distribution")
NOISE = {"pokemon", "pocket", "monsters", "version", "edition"}


def _title(s: str) -> set:
    """The words of a title that tell it from the others (single figures kept: "Black 2" is not "Black")."""
    s = unicodedata.normalize("NFKD", s.replace("œ", "oe").replace("Œ", "oe")).encode("ascii", "ignore").decode().lower()
    return {w for w in re.split(r"[^a-z0-9]+", s) if len(w) > 1 or w.isdigit()}


def direct(rom: Path, info: dict):
    """(url, libretro name) of the box of a game the engine knows, or None: every word of its title must be in
    the name of a box of its language, and one title only must fit best (else the agent decides)."""
    g = next((g for n, g in games.GAMES.items() if games.rom_path(n) == rom), None)
    tags = REGION.get((g or {}).get("lang"))
    if not g or not tags:
        return None
    want_all = _title(g["title"])
    want = want_all - NOISE
    if not want:
        return None
    fits = []
    for repo in REPOS.get(info.get("console", ""), []):
        for name in libretro_names(repo):
            if not any(t in name for t in tags) or any(s in name for s in NOT_A_BOX):
                continue
            have_all = _title(name.split("(")[0])
            have = have_all - NOISE
            # (a word also fits its one-letter-longer form: "Bleu" is the box "Version Bleue")
            found = all(w in have or any(len(w) > 3 and h.startswith(w) and len(h) == len(w) + 1 for h in have) for w in want)
            if found and ("pokemon" not in want_all or have_all & {"pokemon", "pocket"}):
                # closest title first, then the plainest release (no revision tag), then the shortest name
                fits.append((len(want) / len(have), -name.count("("), -len(name), repo, name))
    if not fits:
        return None
    fits.sort(reverse=True)
    top = fits[0]
    titles = {f[4].split("(")[0].strip() for f in fits if f[0] == top[0]}
    if len(titles) > 1 or (top[0] < 0.5 and len({f[4].split("(")[0].strip() for f in fits}) > 1):
        return None
    return LIBRETRO.format(repo=top[3], name=top[4]), top[4]


def shortlist(info: dict, n=30) -> list:
    """(repo, name) of the libretro boxes whose names share the most words with the ROM's title and file name."""
    key = _words(info.get("header_title", "")) | _words(Path(info["file"]).stem)
    key |= {w[:-1] for w in key if len(w) > 4}  # "pokemo" from a cut header still matches "pokemon"
    scored = []
    for repo in REPOS.get(info.get("console", ""), []):
        for name in libretro_names(repo):
            w = _words(name)
            score = len(key & w) + sum(1 for k in key for x in w if len(k) > 3 and x.startswith(k) and k != x) * 0.5
            if score:
                scored.append((score, repo, name))
    scored.sort(key=lambda s: -s[0])
    return [(r, nm) for _, r, nm in scored[:n]]


# --- the agent --------------------------------------------------------------------------------------

def claude_run(claude: str, prompt: str, tools: list, turns: int, what: str) -> str:
    work = RUNTIME / "covers-agent"
    work.mkdir(parents=True, exist_ok=True)
    home_claude = Path(os.environ.get("USERPROFILE", "")) / ".claude"
    settings = {"disableAllHooks": True,
                "claudeMdExcludes": [str(ROOT / "CLAUDE.md"), str(home_claude / "CLAUDE.md"), str(home_claude / "RTK.md"),
                                     "**/.claude/CLAUDE.md", "**/.claude/RTK.md"]}
    cmd = [claude, "-p", prompt, "--model", MODEL, "--effort", "low", "--output-format", "json",
           "--permission-mode", "dontAsk", "--strict-mcp-config", "--settings", json.dumps(settings),
           "--max-turns", str(turns), "--disallowedTools", "Bash", "Read", "Edit", "Write", "Grep", "Glob"]
    if tools:
        cmd += ["--allowedTools", *tools]
    else:
        cmd += ["WebSearch", "WebFetch"]  # no tool at all: one answer
    log(f"  agent ({what}): {MODEL} · effort low · outils {', '.join(tools) or 'aucun'}")
    log("  prompt:", prompt.replace("\n", " ⏎ ")[:4000])
    t0 = time.time()
    p = subprocess.run(cmd, cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       stdin=subprocess.DEVNULL, timeout=900, creationflags=CREATE_NO_WINDOW)
    try:
        out = json.loads(p.stdout)
    except ValueError:
        log("  agent: réponse illisible (code", p.returncode, "):", (p.stdout or p.stderr)[-600:])
        return ""
    log(f"  agent: {time.time() - t0:.0f} s · {out.get('total_cost_usd', 0):.4f} $ · {out.get('num_turns', '?')} tours")
    return out.get("result") or ""


FIND = """You find the box art (front cover) of a Game Boy / GBA game for a game launcher. Be quick and frugal:
search the web only if the ROM is not obviously a known release (at most 3 searches).

ROM: {info}

Box-art scans available on libretro-thumbnails (same style for every game, preferred), closest names to this ROM:
{names}

1. Identify the game: official release (version, region and language: match the ROM's language, e.g. a French
   ROM gets the French box) or a ROM hack (fan game: find its real title).
2. "libretro": the exact names from the list above that show THIS game's box, best first (empty if none fits:
   never another game's box, a hack gets the base game's box only if it has no art of its own and keeps its look).
3. "urls": up to 4 other DIRECT image links (.png/.jpg) of its front box art, only if libretro has nothing that
   fits (e.g. a ROM hack's own cover on PokéCommunity, GitHub, a wiki).

Answer with ONE JSON object and nothing else:
{{"kind": "official" or "romhack", "name": "full game name", "region": "...", "libretro": ["..."], "urls": ["..."],
  "notes": "how you identified it, in one or two sentences", "look": "what its box should show (mascot, colours, mood)"}}"""

DRAW = """Draw the front box art of this Game Boy game as ONE SVG for a game launcher (no real cover exists).

Game: {desc}
ROM: {info}

Rules: <svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512">; vector shapes
only (gradients, paths, circles; no <image>, no external links, no scripts, no filters other than blur);
a box-art layout: a dark band at the top with "{console}" in small caps, the game's title big and bold as a logo
(font-family="sans-serif" font-weight="bold", with an outline stroke), a central illustration of its mascot /
key scene built from shapes, rich colours matching the game, a thin white border. Keep it under 9000 characters.
Answer with the SVG only."""


def find(claude: str, info: dict) -> dict:
    names = shortlist(info)
    listed = "\n".join(f"- {nm}" for _, nm in names) or "(none: list unavailable)"
    text = claude_run(claude, FIND.format(info=json.dumps(info, ensure_ascii=False), names=listed),
                      ["WebSearch", "WebFetch"], 10, "identification")
    log("  agent répond:", text.replace("\n", " ")[:3000])
    m = re.search(r"\{.*\}", text, re.S)
    try:
        desc = json.loads(m.group(0)) if m else {}
    except ValueError:
        log("  agent: JSON illisible")
        return {}
    repo_of = {nm: r for r, nm in names}
    urls = []
    for nm in desc.get("libretro") or []:
        if nm in repo_of:
            urls.append(LIBRETRO.format(repo=repo_of[nm], name=nm))
        else:
            log("  nom libretro hors liste ignoré:", nm)
    desc["_urls"] = urls + [str(u) for u in desc.get("urls") or []]
    return desc


# --- pictures ---------------------------------------------------------------------------------------

def download(url: str):
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(fetch(url)))
        im.load()
    except Exception as e:  # noqa: BLE001 - any failure = next link
        return None, f"{type(e).__name__}: {str(e)[:120]}"
    if min(im.size) < 120:
        return None, f"trop petite ({im.size[0]}x{im.size[1]})"
    ratio = im.size[0] / im.size[1]
    if not 0.5 <= ratio <= 2.0:
        return None, f"proportions d'une bannière, pas d'une boîte ({im.size[0]}x{im.size[1]})"
    return im, f"ok {im.size[0]}x{im.size[1]}"


def normalise(im):
    """The common format: RGB, COVER_H high, width within the ratio bounds (centre crop), PNG."""
    from PIL import Image
    im = im.convert("RGBA")
    bg = Image.new("RGBA", im.size, (17, 20, 24, 255))
    im = Image.alpha_composite(bg, im).convert("RGB")
    w, h = im.size
    ratio = w / h
    if ratio > MAX_RATIO:
        nw = int(h * MAX_RATIO)
        im = im.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    elif ratio < MIN_RATIO:
        nh = int(w / MIN_RATIO)
        im = im.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    w, h = im.size
    return im.resize((max(1, round(w * COVER_H / h)), COVER_H), Image.LANCZOS)


def draw(claude: str, info: dict, desc: dict, stem: str):
    """Claude draws the box as SVG, resvg renders it. (image, why) or (None, why)."""
    from PIL import Image
    import resvg_py
    keep = {k: desc.get(k) for k in ("kind", "name", "region", "notes", "look")}
    text = claude_run(claude, DRAW.format(desc=json.dumps(keep, ensure_ascii=False), info=json.dumps(info, ensure_ascii=False),
                                          console=info.get("console", "Game Boy").upper()), [], 1, "dessin SVG")
    m = re.search(r"<svg\b.*</svg>", text, re.S)
    if not m:
        log("  dessin: pas de SVG dans la réponse:", text[:300].replace("\n", " "))
        return None, "pas de SVG"
    svg = m.group(0)
    if re.search(r"<script|xlink:href=\"(?!#)|href=\"http", svg, re.I):
        return None, "SVG refusé (script ou lien externe)"
    (RUNTIME / "covers-agent" / f"{stem}.svg").write_text(svg, encoding="utf-8")  # kept for the log
    try:
        png = resvg_py.svg_to_bytes(svg_string=svg, width=COVER_H, height=COVER_H, background="#111418")
        im = Image.open(io.BytesIO(bytes(png)))
        im.load()
    except Exception as e:  # noqa: BLE001
        return None, f"rendu resvg impossible: {e}"
    return im, f"dessinée par Claude en SVG ({len(svg)} caractères, runtime/covers-agent/{stem}.svg), rendue par resvg"


# --- the job ----------------------------------------------------------------------------------------

def one(claude: str, rom: Path) -> bool:
    """Finds and saves the picture of one ROM. False = nothing usable (tried again later)."""
    t0 = time.time()
    info = rom_info(rom)
    log(f"{rom.name}: en-tête", json.dumps(info, ensure_ascii=False))
    picked = desc = None
    hit = direct(rom, info)
    if hit:  # a game the engine knows: no agent
        im, why = download(hit[0])
        log("  jeu connu du moteur, boîte libretro :", hit[1], "→", why)
        if im is not None:
            picked = (normalise(im), f"téléchargée sans agent : {hit[0]}")
    if picked is None:
        desc = find(claude, info)
        if not desc:
            log("  rien : agent sans réponse, nouvel essai plus tard")
            return False
        log(f"  identifié: {desc.get('kind', '?')} · {desc.get('name', '?')} · {desc.get('region', '')} · {desc.get('notes', '')}")
        for url in desc["_urls"][:8]:
            im, why = download(url)
            log("  essai", url, "→", why)
            if im is not None:
                picked = (normalise(im), f"téléchargée : {url}")
                break
    if picked is None:
        log("  aucune image utilisable : Claude dessine la jaquette")
        im, why = draw(claude, info, desc, rom.stem)
        log("  dessin →", why)
        if im is not None:
            picked = (normalise(im), why)
    if picked is None:
        log("  rien d'utilisable, nouvel essai plus tard")
        return False
    if cover_file(rom) is None:  # the owner may have put one meanwhile: theirs wins
        out = rom.with_suffix(".png")
        tmp = out.with_suffix(".png.part")  # (the window never reads a half-written picture)
        picked[0].save(tmp, format="PNG")
        tmp.replace(out)
        log(f"  choix: {picked[1]} → {out.name} ({picked[0].size[0]}x{picked[0].size[1]}) en {time.time() - t0:.1f} s")
    return True


def run(claude: str):
    from concurrent.futures import ThreadPoolExecutor
    memo = {}
    try:
        memo = json.loads(MEMO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    roms = sorted(p for p in ROM_DIR.glob("*") if p.suffix.lower() in ROM_EXTS)
    todo = [r for r in roms if cover_file(r) is None]
    if not todo:
        return
    t0 = time.time()
    log(f"=== jaquettes : {len(todo)} ROM sans image ({', '.join(r.name for r in todo)})")
    wait = [r for r in todo if time.time() - memo.get(f"{r.name}:{r.stat().st_size}", {}).get("failed_at", 0) < RETRY_HOURS * 3600]
    for rom in wait:
        log(f"{rom.name}: échec récent, nouvel essai après {RETRY_HOURS} h")
    todo = [r for r in todo if r not in wait]
    if not todo:
        return
    consoles = {{".gba": "Game Boy Advance", ".nds": "Nintendo DS"}.get(r.suffix.lower(), "Game Boy") for r in todo}
    repos = sorted({repo for c in consoles for repo in REPOS[c]})

    def job(rom):
        _MINE.lines = []
        key = f"{rom.name}:{rom.stat().st_size}"
        try:
            ok = one(claude, rom)
        except Exception as e:  # noqa: BLE001 - one bad ROM must not stop the others
            ok = False
            log(f"  erreur: {type(e).__name__}: {e}")
        flush_log()
        with _LOCK:
            if ok:
                memo.pop(key, None)
            else:
                memo[key] = {"failed_at": time.time()}
            MEMO.write_text(json.dumps(memo, indent=1), encoding="utf-8")

    with ThreadPoolExecutor(max_workers=WORKERS + len(repos)) as pool:
        lists = [pool.submit(libretro_names, repo) for repo in repos]  # every list of names at once
        list(pool.map(job, todo))  # (a ROM only waits for the lists of its own console)
        for f in lists:
            f.result()
    log(f"=== fini en {time.time() - t0:.0f} s")


def main(args):
    claude = args[args.index("--claude") + 1] if "--claude" in args else "claude"
    lock = RUNTIME / "covers.lock"
    RUNTIME.mkdir(exist_ok=True)
    if lock.exists() and time.time() - lock.stat().st_mtime < 1800:
        return  # another run is on it
    lock.write_text(str(os.getpid()))
    try:
        run(claude)
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    main(sys.argv[1:])
