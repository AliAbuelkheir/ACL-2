"""Turn graph-shaped results (nodes and edges) into tables, statements and a drawing.

Only templates with a 'graph' entry return nodes and edges (race podium, grid gains,
fastest pit stops). Their rows say which column is which node; nothing is invented.
"""
import matplotlib
matplotlib.use('Agg')   # draw without a window
import matplotlib.pyplot as plt
import networkx as nx
import pandas as pd

from assistant.templates import TEMPLATES

COLORS = {'Result': '#9AA0A6', 'PitStop': '#9AA0A6', 'Race': '#C8102E', 'Driver': '#15151E', 'Constructor': '#00857C'}


def node_name(label, value):
    # fact nodes (Result, PitStop) have no name, so they are shown with their id
    return label + ' ' + str(value) if label in ('Result', 'PitStop') else str(value)


def is_graphical(template):
    return 'graph' in TEMPLATES[template]


def build(retrieval):
    """Return (nodes table, edges table, relationship statements)."""
    nodes, edges = {}, []
    for row in retrieval['rows']:
        for start_label, start_col, rel, end_label, end_col in TEMPLATES[retrieval['template']]['graph']:
            start, end = node_name(start_label, row[start_col]), node_name(end_label, row[end_col])
            nodes[start], nodes[end] = start_label, end_label
            if (start, rel, end) not in edges:
                edges.append((start, rel, end))
    node_table = pd.DataFrame([{'node': n, 'label': l} for n, l in nodes.items()])
    edge_table = pd.DataFrame(edges, columns=['from', 'relationship', 'to'])
    statements = ['(%s: %s)-[:%s]->(%s: %s)' % (nodes[s], s, r, nodes[e], e) for s, r, e in edges]
    return node_table, edge_table, statements


def draw(retrieval):
    """A matplotlib figure of the subgraph; node colour AND a legend name each label."""
    node_table, edge_table, _ = build(retrieval)
    g = nx.DiGraph()
    for _, n in node_table.iterrows():
        g.add_node(n['node'], label=n['label'])
    for _, e in edge_table.iterrows():
        g.add_edge(e['from'], e['to'], relationship=e['relationship'])

    fig, ax = plt.subplots(figsize=(9, 5.5))
    pos = nx.spring_layout(g, seed=7, k=1.4)
    for label, color in COLORS.items():
        members = [n for n, d in g.nodes(data=True) if d['label'] == label]
        if members:
            nx.draw_networkx_nodes(g, pos, nodelist=members, node_color=color, node_size=900, ax=ax, label=label)
    nx.draw_networkx_edges(g, pos, ax=ax, arrows=True, arrowsize=14, edge_color='#5F6368', node_size=900)
    # names go just below their node, on a white box, so they stay readable on dark nodes
    below = {n: (x, y - 0.13) for n, (x, y) in pos.items()}
    nx.draw_networkx_labels(g, below, ax=ax, font_size=9, labels={n: n.replace(' Grand Prix', ' GP') for n in g.nodes},
                            bbox={'facecolor': 'white', 'edgecolor': 'none', 'alpha': 0.9, 'pad': 1.5})
    nx.draw_networkx_edge_labels(g, pos, ax=ax, font_size=7, font_color='#4B5563',
                                 edge_labels=nx.get_edge_attributes(g, 'relationship'))
    ax.legend(loc='upper left', fontsize=8, frameon=False, markerscale=0.5)
    ax.axis('off')
    fig.tight_layout()
    return fig
