"""Bonus — Global summaries via Louvain community detection (Microsoft GraphRAG Global Search).

Builds an undirected projection of the knowledge graph over non-structural edges
(excluding high-degree hubs during clustering), detects communities with
`networkx.community.louvain_communities`, summarizes each community with MODEL_FAST,
and answers corpus-level / aggregation questions via map-reduce over community summaries.

    python -m kb.global_rag --eval-aggregation
    python -m kb.global_rag "Which centrality measures use link direction?"
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict

import networkx as nx

from . import benchmark, config, llm
from .flat_rag import generate
from .graph_build import load
from .graph_rag import HUB_DEGREE, SKIP_RELATIONS

COMMUNITY_FILE = config.OUT / "community_summaries.json"

SUMMARY_SYSTEM = """You summarize one thematic community from the Graph Nexus knowledge graph.
Using ONLY the provided facts and page titles, write a concise summary (at most 180 words)
that captures the key APIs, options, behaviours, defaults, and exceptions in this cluster.
Keep exact API names and cite the source page slug in square brackets [slug] after each claim."""

MAP_SYSTEM = """You extract relevant points from a community summary to help answer a question
about the Graph Nexus SDK.
Reply with one JSON object and nothing else:
{"score": <integer 0-10, 0 if irrelevant>, "points": "<bullet points with [slug] citations, or empty>"}"""


def _cluster_graph(g: nx.MultiDiGraph) -> nx.Graph:
    """Undirected projection excluding structural edges and high-degree hubs for clean communities."""
    ug = nx.Graph()
    for u, v, d in g.edges(data=True):
        rel = d.get("relation", "")
        if rel in SKIP_RELATIONS:
            continue
        if g.degree(u) > HUB_DEGREE or g.degree(v) > HUB_DEGREE:
            continue
        if d.get("layer") == "llm" or rel in {"RELATED", "MENTIONED_IN", "MENTIONS"}:
            w = float(d.get("weight", 1.0)) + (2.0 if d.get("layer") == "llm" else 0.0)
            if ug.has_edge(u, v):
                ug[u][v]["weight"] += w
            else:
                ug.add_edge(u, v, weight=w)
    return ug


def build_communities(min_size: int = 3, rebuild: bool = False) -> dict:
    """Detect Louvain communities and summarize each non-trivial community with MODEL_FAST."""
    if COMMUNITY_FILE.exists() and not rebuild:
        return json.loads(COMMUNITY_FILE.read_text(encoding="utf-8"))

    g = load()
    ug = _cluster_graph(g)
    comms = sorted(
        (c for c in nx.community.louvain_communities(ug, weight="weight", seed=42) if len(c) >= min_size),
        key=len,
        reverse=True,
    )

    llm.reset_usage()
    jobs = []
    for idx, nodes in enumerate(comms):
        pages = sorted({n[5:] for n in nodes if n.startswith("page:")})
        facts: list[str] = []
        seen: set[str] = set()
        for u, v, d in g.edges(data=True):
            if d.get("layer") == "llm" and (u in nodes or v in nodes):
                src = d.get("source", "")
                if src:
                    pages.append(src)
                line = f"{g.nodes[u].get('label', u)} -[{d['relation']}]-> {g.nodes[v].get('label', v)} [{src}] \"{d.get('evidence', '')}\""
                if line not in seen:
                    seen.add(line)
                    facts.append(line)
        pages = list(dict.fromkeys(pages))
        node_labels = [g.nodes[n].get("label", n) for n in sorted(nodes) if not n.startswith("page:")][:25]
        prompt = (
            f"Community {idx} ({len(nodes)} nodes)\n"
            f"Pages: {', '.join(f'[{p}]' for p in pages[:15]) or '(none)'}\n"
            f"Entities: {', '.join(node_labels) or '(none)'}\n\n"
            f"Facts:\n" + ("\n".join(f"- {f}" for f in facts[:35]) or "(none)")
        )
        jobs.append((idx, len(nodes), pages, prompt))

    summaries = llm.pmap(lambda j: llm.chat(j[3], system=SUMMARY_SYSTEM, tier="fast", max_tokens=350).strip(), jobs)
    u = llm.reset_usage()
    items = [
        {"id": idx, "size": size, "pages": pages, "summary": text}
        for (idx, size, pages, _), text in zip(jobs, summaries)
        if text
    ]
    payload = {
        "communities": items,
        "index_stats": {
            "total_communities": len(items),
            "calls": u.calls,
            "input_tokens": u.input_tokens,
            "output_tokens": u.output_tokens,
            "llm_seconds": round(u.seconds, 1),
            "cost_usd": round(u.cost_usd(), 4),
        },
    }
    COMMUNITY_FILE.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    return payload


def _map_community(question: str, comm: dict) -> dict:
    prompt = f"Question: {question}\n\nCommunity {comm['id']} summary:\n{comm['summary']}"
    raw = llm.chat(prompt, system=MAP_SYSTEM, tier="fast", max_tokens=250)
    data = llm.parse_json(raw, default={})
    if not isinstance(data, dict):
        data = {}
    try:
        score = int(data.get("score", 0))
    except (TypeError, ValueError):
        score = 0
    points = str(data.get("points", "") or "").strip()
    return {"id": comm["id"], "score": score, "points": points, "pages": comm["pages"]}


def answer(question: str, top_k: int = 8) -> dict:
    """Global search: map over community summaries (fast tier), then reduce (strong tier)."""
    data = build_communities()
    comms = data["communities"]
    mapped = llm.pmap(lambda c: _map_community(question, c), comms)
    relevant = sorted((m for m in mapped if m["score"] > 0 and m["points"]), key=lambda m: -m["score"])[:top_k]
    if not relevant:
        relevant = mapped[:3]
    context = "\n\n".join(f"[Community {m['id']} (rel={m['score']})]\n{m['points']}" for m in relevant)
    ans = generate(question, context)
    cited = re.findall(r"\[([a-z0-9][a-z0-9-]*)\]", context)
    pages = list(dict.fromkeys(cited or [p for m in relevant for p in m["pages"]]))
    return {
        "answer": ans,
        "pages": pages,
        "communities_used": [m["id"] for m in relevant],
        "context_tokens": llm.approx_tokens(context),
    }


def eval_aggregation() -> None:
    data = build_communities()
    print("Community index stats:", json.dumps(data["index_stats"], indent=2))
    qs = [q for q in benchmark.load_questions() if q["type"] == "aggregation"]
    scores = []
    for q in qs:
        llm.reset_usage()
        out = answer(q["question"])
        u = llm.reset_usage()
        rec = benchmark.page_recall(out["pages"], q["gold_pages"])
        verdict = benchmark.judge(q, out["answer"])
        scores.append(verdict["score"])
        print(f"\n[{q['id']}] score={verdict['score']} recall={rec} calls={u.calls} "
              f"in={u.input_tokens} out={u.output_tokens} cost=${u.cost_usd():.4f} comms={out['communities_used']}")
        print(f"  reason: {verdict['reason']}")
        print(f"  answer: {out['answer']}")
    print(f"\nGlobal summaries aggregation accuracy ({len(qs)} questions): {100 * sum(scores) / len(scores):.0f}%")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--eval-aggregation", action="store_true")
    args = ap.parse_args()
    if args.rebuild:
        build_communities(rebuild=True)
    if args.eval_aggregation:
        eval_aggregation()
    elif args.question:
        out = answer(" ".join(args.question))
        print(out["answer"], "\n\npages:", ", ".join(out["pages"]))
