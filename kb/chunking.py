"""Part 2a — Chunking.

Two strategies so you can *measure* the difference in the benchmark:

  fixed    - sliding window of N characters (the naive baseline, provided)
  heading  - one chunk per markdown section, prefixed with a breadcrumb
             "Page title > H2 > H3" so a chunk still makes sense out of context (you write it)

Every chunk is a dict:
    {"id": "graph-nexus-features-pdf-export#3", "slug": ..., "title": ..., "section": ...,
     "breadcrumb": "PDF Export > Dependencies", "text": "PDF Export > Dependencies\n\nNone. ..."}
"""
from __future__ import annotations

import re

from .crawl import load_pages

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_FENCE = re.compile(r"^```")


def fixed_chunks(page: dict, size: int = 1200, overlap: int = 200) -> list[dict]:
    """Naive baseline: cut the page body every `size` characters with `overlap`."""
    body = page["markdown"]
    out, start, i = [], 0, 0
    while start < len(body):
        text = body[start:start + size]
        out.append(_chunk(page, i, page["title"], text))
        i += 1
        start += size - overlap
    return out


def heading_chunks(page: dict, max_chars: int = 2000) -> list[dict]:
    """One chunk per section, text prefixed with its breadcrumb.

    Rules:
      * A heading line (`## Foo`) starts a new section. Lines inside ``` code fences are
        never headings (code comments often start with '#').
      * The breadcrumb is the page title followed by the *current* H2/H3/... path, e.g.
        "Combos > Arrangements > Lens". The H1 is the page title, do not repeat it.
      * Skip sections whose body (without the breadcrumb) is empty.
      * If a section is longer than `max_chars`, split it on blank lines into pieces of at
        most ~max_chars, each piece keeping the same breadcrumb.
      * Chunk text = breadcrumb + "\\n\\n" + body. Use _chunk() to build the dict.
    """
    in_code = False
    path: list[tuple[int, str]] = []
    buf: list[str] = []
    out: list[dict] = []

    def flush() -> None:
        body = "\n".join(buf).strip()
        if not body:
            return
        crumb = " > ".join([page["title"]] + [t for _, t in path])
        prefix = crumb + "\n\n"
        limit = max(200, max_chars - len(prefix))
        if len(body) <= limit:
            out.append(_chunk(page, len(out), crumb, prefix + body))
            return
        # Split body into atomic blocks on blank lines ONLY outside ``` code fences,
        # so a code fence is never split across chunks even if it contains blank lines or > limit.
        blocks: list[tuple[bool, list[str]]] = []
        cur_lines: list[str] = []
        blk_in_code = False
        has_code = False
        for ln in body.splitlines():
            if _FENCE.match(ln):
                blk_in_code = not blk_in_code
                has_code = True
                cur_lines.append(ln)
            elif not blk_in_code and not ln.strip():
                if cur_lines:
                    blocks.append((has_code, cur_lines))
                    cur_lines = []
                    has_code = False
            else:
                cur_lines.append(ln)
        if cur_lines:
            blocks.append((has_code, cur_lines))

        units: list[str] = []
        for is_code_blk, blk_lines in blocks:
            para = "\n".join(blk_lines).strip()
            if not para:
                continue
            if is_code_blk or len(para) <= limit:
                units.append(para)
                continue
            # Oversized non-code block (e.g. a large markdown table): split on line boundaries.
            cur: list[str] = []
            cur_len = 0
            for ln in blk_lines:
                while len(ln) > limit:
                    if cur:
                        units.append("\n".join(cur))
                        cur, cur_len = [], 0
                    units.append(ln[:limit])
                    ln = ln[limit:]
                add_ln = len(ln) + (1 if cur else 0)
                if cur and cur_len + add_ln > limit:
                    units.append("\n".join(cur))
                    cur, cur_len = [ln], len(ln)
                else:
                    cur.append(ln)
                    cur_len += add_ln
            if cur:
                units.append("\n".join(cur))

        piece: list[str] = []
        piece_len = 0
        for unit in units:
            added = len(unit) + (2 if piece else 0)
            if piece and piece_len + added > limit:
                out.append(_chunk(page, len(out), crumb, prefix + "\n\n".join(piece)))
                piece = [unit]
                piece_len = len(unit)
            else:
                piece.append(unit)
                piece_len += added
        if piece:
            out.append(_chunk(page, len(out), crumb, prefix + "\n\n".join(piece)))

    for line in page["markdown"].splitlines():
        if _FENCE.match(line):
            in_code = not in_code
            buf.append(line)
            continue
        m = None if in_code else _HEADING.match(line)
        if m:
            flush()
            buf = []
            level = len(m.group(1))
            text = m.group(2).strip()
            if level == 1:
                path = []
            else:
                while path and path[-1][0] >= level:
                    path.pop()
                path.append((level, text))
        else:
            buf.append(line)
    flush()
    return out


def _chunk(page: dict, i: int, breadcrumb: str, text: str) -> dict:
    return {"id": f"{page['slug']}#{i}", "slug": page["slug"], "title": page["title"],
            "section": page.get("section", ""), "breadcrumb": breadcrumb, "text": text}


def build_chunks(strategy: str = "heading", pages: list[dict] | None = None) -> list[dict]:
    pages = pages if pages is not None else load_pages()
    fn = heading_chunks if strategy == "heading" else fixed_chunks
    return [c for p in pages for c in fn(p)]


if __name__ == "__main__":
    for strategy in ("fixed", "heading"):
        chunks = build_chunks(strategy)
        sizes = sorted(len(c["text"]) for c in chunks)
        print(f"{strategy:8s} {len(chunks):5d} chunks, median {sizes[len(sizes) // 2]} chars, max {sizes[-1]}")
    sample = [c for c in build_chunks("heading") if c["slug"].endswith("pdf-export")][:3]
    for c in sample:
        print("\n---", c["id"], "|", c["breadcrumb"], "\n", c["text"][:300])
