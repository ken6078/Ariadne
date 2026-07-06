#!/usr/bin/env python3
"""Visualize webgraph (DirectedGraph JSON) and plantree (plan_tree.json).

Usage:
    python scripts/visualize_graphs.py --webgraph results/.../webgraph.json --plantree results/.../plantree/plan_tree.json --outdir ./viz

Generates PNG images for quick inspection.
"""
import argparse
import json
import os
from pathlib import Path

import matplotlib.pyplot as plt
import networkx as nx


def draw_webgraph(path: str, outpath: str) -> None:
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    G = nx.DiGraph()
    states = data.get('states', {})
    edges = data.get('edges', [])

    for uid, info in states.items():
        label = uid[:8]
        url = info.get('url', '')
        G.add_node(uid, label=label, url=url)

    for e in edges:
        frm = e.get('from')
        to = e.get('to')
        typ = e.get('action_type', '')
        G.add_edge(frm, to, label=typ)

    if G.number_of_nodes() == 0:
        print('No nodes in webgraph')
        return

    plt.figure(figsize=(12, 8))
    pos = nx.spring_layout(G, seed=42)
    labels = {n: d.get('label', n[:8]) for n, d in G.nodes(data=True)}
    nx.draw_networkx_nodes(G, pos, node_size=600, node_color='lightblue')
    nx.draw_networkx_labels(G, pos, labels, font_size=8)
    nx.draw_networkx_edges(G, pos, arrows=True, arrowstyle='->')
    edge_labels = {(u, v): d.get('label', '') for u, v, d in G.edges(data=True)}
    nx.draw_networkx_edge_labels(G, pos, edge_labels=edge_labels, font_size=7)
    plt.axis('off')
    plt.title('Webgraph')
    plt.tight_layout()
    plt.savefig(outpath, dpi=150)
    plt.close()
    print(f'Webgraph saved -> {outpath}')


def draw_plantree(path: str, outpath: str) -> None:
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    # data is expected to be a list of snapshots
    if not isinstance(data, list):
        print('Plantree format unexpected')
        return

    G = nx.DiGraph()
    for i, snap in enumerate(data):
        node_label = f"step_{i:03d}" if isinstance(snap, dict) and 'step' in snap else f"{i}"
        G.add_node(i, label=node_label)
        if i > 0:
            G.add_edge(i - 1, i)

    plt.figure(figsize=(12, 3))
    pos = {n: (n, 0) for n in G.nodes()}
    labels = {n: d.get('label', str(n)) for n, d in G.nodes(data=True)}
    nx.draw(G, pos, with_labels=False, node_size=400, node_color='lightgreen')
    nx.draw_networkx_labels(G, pos, labels, font_size=8)
    plt.axis('off')
    plt.title('Plan Tree (plantree)')
    plt.tight_layout()
    plt.savefig(outpath, dpi=150)
    plt.close()
    print(f'Plantree saved -> {outpath}')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--webgraph', help='path to webgraph JSON', required=False)
    parser.add_argument('--plantree', help='path to plantree JSON', required=False)
    parser.add_argument('--outdir', help='output directory', default='viz')
    args = parser.parse_args()

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    if args.webgraph:
        draw_webgraph(args.webgraph, str(outdir / 'webgraph.png'))
    if args.plantree:
        draw_plantree(args.plantree, str(outdir / 'plantree.png'))


if __name__ == '__main__':
    main()
