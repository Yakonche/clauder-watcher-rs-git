"""Turns a player's guide PDF into what an agent can use: data/guides/<game>.md (the text, page by page, with a
table of contents giving line numbers: the agents have no grep) and data/guides/<game>/ (the PDF's maps and large
pictures as WebP, named in the text where they appear; the small game screenshots are left out: the agent sees
the real game).

    python build/guide_from_pdf.py <game> <file.pdf> ["title"]

Needs PyMuPDF (pip install pymupdf; not a dependency of the program itself).
"""
import io
import sys
from pathlib import Path

import pymupdf
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
MIN_AREA, MIN_SIDE, MAX_SIDE = 110_000, 250, 1000  # a picture worth keeping; its longer side once saved


def main(game, pdf, title):
    doc = pymupdf.open(pdf)
    out_dir = ROOT / "data" / "guides" / game
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.webp"):
        old.unlink()
    seen, pages, kept = set(), [], 0
    for n, page in enumerate(doc, 1):
        text = "\n".join(ln.rstrip() for ln in page.get_text().splitlines() if ln.strip())
        pics = []
        for k, im in enumerate(page.get_images(full=True), 1):
            xref, w, h = im[0], im[2], im[3]
            if xref in seen or w * h < MIN_AREA or min(w, h) < MIN_SIDE:
                continue
            seen.add(xref)
            try:
                pix = pymupdf.Pixmap(doc, xref)
                if pix.n - pix.alpha >= 4:  # CMYK
                    pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
            except Exception as e:  # noqa: BLE001
                print(f"page {n} image {k}: {e!r}")
                continue
            # decoration (a Pokémon's artwork on a white page) is no help: maps are made of 16-pixel tiles and
            # have next to no plain white
            small = img.resize((64, 64))
            white = sum(1 for p in small.getdata() if min(p) > 238) / 4096
            if white > 0.30 and (w % 16 or h % 16):
                continue
            if max(img.size) > MAX_SIDE:
                r = MAX_SIDE / max(img.size)
                img = img.resize((round(img.width * r), round(img.height * r)), Image.LANCZOS)
            name = f"p{n:03d}-{k}.webp"
            buf = io.BytesIO()
            img.save(buf, "WEBP", lossless=True, quality=80, method=4)
            if buf.tell() > 200_000:  # a photo-like picture: lossy is far smaller
                buf = io.BytesIO()
                img.save(buf, "WEBP", quality=85, method=6)
            (out_dir / name).write_bytes(buf.getvalue())
            pics.append((name, img.size))
            kept += 1
        first = next((ln for ln in text.splitlines() if len(ln) > 3), "")[:70]
        pages.append((n, first, text, pics))

    head = [
        f"# {title} — guide du joueur",
        "",
        "Texte du guide officiel (PDF fourni avec la ROM), page par page, en anglais. Tu n'as pas de recherche : sers-toi du",
        "sommaire ci-dessous, puis lis seulement les lignes utiles (`Read guide.md` avec `offset` = la ligne et `limit` = 80).",
        "Les cartes et grands schémas du PDF sont dans `guide/` : une ligne « Image : guide/p012-3.webp » sous le texte d'une",
        "page signale une image de cette page ; `Read` ce fichier quand tu as besoin de la carte (ça coûte des tokens : seulement",
        "si le texte ne suffit pas). Les petites captures d'écran du PDF ne sont pas reprises.",
        "",
        "## Sommaire (ligne : page — début de la page ; ▣ = la page a des images)",
    ]
    body, at = [], {}
    start = len(head) + len(pages) + 1  # the table of contents has one line per page, then an empty line
    for n, first, text, pics in pages:
        at[n] = start + len(body) + 1
        body.append(f"## Page {n}")
        body += text.splitlines()
        body += [f"Image : guide/{name} ({w}×{h})" for name, (w, h) in pics]
        body.append("")
    toc = [f"- {at[n]} : page {n} — {first}{' ▣' if pics else ''}" for n, first, _, pics in pages]
    md = ROOT / "data" / "guides" / f"{game}.md"
    md.write_text("\n".join(head + toc + [""] + body), encoding="utf-8", newline="\n")
    size = sum(p.stat().st_size for p in out_dir.glob("*.webp"))
    print(f"{md}: {len(pages)} pages, {len(head) + len(toc) + 1 + len(body)} lines; {kept} pictures in {out_dir} ({size // 1024} KB)")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else sys.argv[1])
