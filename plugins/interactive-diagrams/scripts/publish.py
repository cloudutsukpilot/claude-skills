#!/usr/bin/env python3
"""Publish a diagram into a site: build it, copy the page, embed it in a post.

  python3 publish.py diagrams/<name>/diagram.yml --site <site repo>
                     [--dest assets/diagrams/<name>] [--post <post file>] [--append] [--height 860]

  1. builds the page with build.py (validate, then the hand placement in layout.yml if there is one),
  2. copies it to <site>/<dest>/index.html (default dest: assets/diagrams/<name>; logos are inlined, so
     the one file is all a site needs),
  3. with --post, embeds it in that post (Markdown or HTML) with an iframe:
       - an iframe whose src is the page already there: nothing to do (the copy updated it),
       - else a marker line `<!-- diagram: <name> -->`: the iframe goes right after it,
       - else, with --append: at the end of the post,
       - else: nothing changes and it says where to put the marker.

It prints the iframe either way. It never commits: open the change in the site's repo as a PR.
Exit codes: 0 done, 1 the post has no place for the iframe, 2 the build or a path failed.
"""

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def diagram_name(yml: Path) -> str:
    return yml.parent.name if yml.stem == "diagram" else yml.stem


def iframe(src: str, name: str, height: int) -> str:
    return (f'<iframe src="{src}" title="{name} diagram" style="width:100%;height:{height}px;border:0" '
            f'loading="lazy" allowfullscreen></iframe>')


def fail(msg: str, code: int = 2):
    print(f"publish: {msg}", file=sys.stderr)
    sys.exit(code)


def embed(post: Path, name: str, src: str, tag: str, append: bool):
    """Returns (new text or None when the post already embeds the page, message). Checked before anything
    is copied, so a post with no place for the iframe leaves the site untouched (exit 1)."""
    text = post.read_text(encoding="utf-8")
    if re.search(r'<iframe[^>]*\ssrc="' + re.escape(src) + '"', text):
        return None, f"{post} already embeds {src}"
    marker = re.compile(r"^[ \t]*<!--\s*diagram:\s*" + re.escape(name) + r"\s*-->[ \t]*$", re.M)
    m = marker.search(text)
    if m:
        return text[:m.end()] + "\n\n" + tag + text[m.end():], f"embedded in {post} after its marker"
    if append:
        return text.rstrip("\n") + "\n\n" + tag + "\n", f"embedded in {post} at the end"
    fail(f"{post} has no place for the diagram: add a line `<!-- diagram: {name} -->` where it should go "
         f"(or pass --append); nothing was changed", 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", type=Path, help="the diagram's YAML file (diagrams/<name>/diagram.yml)")
    ap.add_argument("--site", type=Path, required=True, help="root of the site's repo (the folder its build serves from)")
    ap.add_argument("--dest", help="folder in the site for the page (default: assets/diagrams/<name>)")
    ap.add_argument("--post", type=Path, help="post or page to embed the diagram in (path in the site, or absolute)")
    ap.add_argument("--append", action="store_true", help="with --post: put the iframe at the end when there is no marker")
    ap.add_argument("--height", type=int, default=860, help="iframe height in pixels (default 860)")
    a = ap.parse_args()

    yml = a.path.resolve()
    if not yml.is_file():
        fail(f"no such file: {a.path}")
    site = a.site.resolve()
    if not site.is_dir():
        fail(f"no such site folder: {a.site}")
    name = diagram_name(yml)
    dest = (a.dest or f"assets/diagrams/{name}").strip("/")
    target = (site / dest).resolve()
    if site not in target.parents:
        fail(f"--dest must be a folder inside the site: {dest}")
    src = f"/{dest}/index.html"
    tag = iframe(src, name, a.height)
    post, new_text, msg = None, None, None
    if a.post:
        post = a.post if a.post.is_absolute() else site / a.post
        if not post.is_file():
            fail(f"no such post: {a.post}")
        new_text, msg = embed(post, name, src, tag, a.append)

    page = yml.with_name("index.html") if yml.stem == "diagram" else yml.with_suffix(".html")
    p = subprocess.run([sys.executable, str(HERE / "build.py"), str(yml), "-o", str(page)],
                       capture_output=True, text=True)
    if p.returncode != 0:
        sys.stderr.write(p.stdout + p.stderr)
        fail("the build failed; nothing was copied")

    target.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(page, target / "index.html")
    print(f"Copied {page} -> {target / 'index.html'}")
    if new_text is not None:
        post.write_text(new_text, encoding="utf-8")
    if msg:
        print(msg)
    print("Embed with:\n  " + tag)


if __name__ == "__main__":
    main()
