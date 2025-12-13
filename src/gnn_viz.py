import matplotlib.pyplot as plt
import networkx as nx
from networkx.algorithms import community
import numpy as np
from matplotlib.patches import Patch
import warnings
from src.core import init_system

warnings.filterwarnings('ignore')

def plot_knowledge_graph(G, save_path='kg_network.png'):
    fig, ax = plt.subplots(figsize=(16, 12), facecolor='white')
    
    # Chapter Colors
    chapters = {}
    for n in G.nodes():
        c = G.nodes[n].get('chapter', 'X')
        chapters.setdefault(c, []).append(n)
        
    uni = list(chapters.keys())
    cols = plt.cm.Set3(np.linspace(0, 1, len(uni)))
    chap_cols = dict(zip(uni, cols))
    node_cols = [chap_cols[G.nodes[n].get('chapter','X')] for n in G.nodes()]
    
    pos = nx.spring_layout(G, k=2, seed=42)
    nx.draw_networkx_edges(G, pos, alpha=0.2, ax=ax)
    nx.draw_networkx_nodes(G, pos, node_color=node_cols, node_size=300, ax=ax)
    
    deg = sorted([d for n,d in G.degree()], reverse=True)[min(30, len(G))]
    lbls = {n:n for n in G if G.degree(n) >= deg}
    nx.draw_networkx_labels(G, pos, lbls, font_size=8, ax=ax)
    
    ax.legend(handles=[Patch(facecolor=chap_cols[c], label=c) for c in uni], loc='upper right')
    plt.savefig(save_path)
    print(f"Saved {save_path}")

def plot_communities(G, save_path='kg_communities.png'):
    fig, ax = plt.subplots(figsize=(16, 12))
    coms = list(community.louvain_communities(G, seed=42))
    node_map = {n: i for i, c in enumerate(coms) for n in c}
    cols = plt.cm.tab20(np.linspace(0,1,len(coms)))
    node_cols = [cols[node_map[n]] for n in G.nodes()]
    
    pos = nx.spring_layout(G, k=2, seed=42)
    nx.draw(G, pos, node_color=node_cols, with_labels=False, node_size=300, alpha=0.8, ax=ax)
    plt.savefig(save_path)
    print(f"Saved {save_path}")

if __name__ == "__main__":
    sys = init_system()
    plot_knowledge_graph(sys['kg'])
    plot_communities(sys['kg'])
