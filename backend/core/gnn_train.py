"""
backend/core/gnn_train.py
Full GNN training script including GCN, GAT, and Contrastive Loss.
Preserved from the original src/gnn_train.py with import path updated.
"""
import torch
import os
import pickle
import numpy as np
import torch.nn.functional as F
from torch_geometric.data import Data
from torch_geometric.nn import GCNConv, GATConv
from sklearn.metrics.pairwise import cosine_similarity
from backend.core.core import init_system

device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')

# --- 1. Pair Creation Logic ---
def create_positive_pairs(G, num_pairs=1000):
    pos_pairs = []
    nodes = list(G.nodes())
    
    # Strategy 1: Chapter neighbors
    chap_map = {}
    for i, n in enumerate(nodes):
        c = G.nodes[n].get('chapter','X')
        chap_map.setdefault(c, []).append(i)
        
    for c, idxs in chap_map.items():
        if len(idxs) > 1:
            for _ in range(num_pairs // len(chap_map)):
                i1, i2 = np.random.choice(idxs, 2, replace=False)
                pos_pairs.append((i1, i2))

    # Strategy 2: Graph Neighbors
    for i, n in enumerate(nodes):
        nbrs = list(G.neighbors(n))
        if nbrs:
            for _ in range(min(2, len(nbrs))):
                nbr = np.random.choice(nbrs)
                j = nodes.index(nbr)
                pos_pairs.append((i, j))
                
    return pos_pairs

def create_negative_pairs(pos_pairs, num_nodes):
    neg_pairs = []
    pos_set = set(pos_pairs)
    while len(neg_pairs) < len(pos_pairs):
        i, j = np.random.choice(num_nodes, 2, replace=False)
        if (i, j) not in pos_set and (j, i) not in pos_set:
            neg_pairs.append((i, j))
    return neg_pairs

# --- 2. Models ---
class GNNEmbedder(torch.nn.Module):
    def __init__(self, in_dim, hid_dim, out_dim):
        super().__init__()
        self.proj = torch.nn.Linear(in_dim, hid_dim)
        self.conv1 = GCNConv(hid_dim, hid_dim)
        self.conv2 = GCNConv(hid_dim, hid_dim)
        self.conv3 = GCNConv(hid_dim, out_dim)
        
    def forward(self, x, edge_index):
        x = F.relu(self.proj(x))
        x = F.relu(self.conv1(x, edge_index))
        x = F.relu(self.conv2(x, edge_index))
        x = self.conv3(x, edge_index)
        return F.normalize(x, p=2, dim=1)

class GATEmbedder(torch.nn.Module):
    def __init__(self, in_dim, hid_dim, out_dim, heads=4):
        super().__init__()
        self.proj = torch.nn.Linear(in_dim, hid_dim)
        self.conv1 = GATConv(hid_dim, hid_dim, heads=heads)
        self.conv2 = GATConv(hid_dim * heads, out_dim, heads=1)
        
    def forward(self, x, edge_index):
        x = F.relu(self.proj(x))
        x = F.elu(self.conv1(x, edge_index))
        x = self.conv2(x, edge_index)
        return F.normalize(x, p=2, dim=1)

# --- 3. Loss ---
def contrastive_loss(emb, pos, neg, margin=0.5):
    loss = 0
    for i in range(min(len(pos), len(neg))):
        u1, v1 = pos[i]
        u2, v2 = neg[i]
        
        anc = emb[u1]
        p = emb[v1]
        n = emb[v2]
        
        pos_dist = torch.norm(anc - p, p=2)
        neg_dist = torch.norm(anc - n, p=2)
        
        loss += F.relu(pos_dist - neg_dist + margin)
    return loss / len(pos)

# --- 4. Main Training ---
def main():
    sys = init_system()
    G = sys['kg']
    ret = sys['retriever']
    
    if not ret.use_emb:
        print("Error: No base embeddings.")
        return

    # Data Prep
    nodes = list(G.nodes())
    node_map = {n: i for i, n in enumerate(nodes)}
    edge_index = []
    for u, v in G.edges():
        edge_index.append([node_map[u], node_map[v]])
        edge_index.append([node_map[v], node_map[u]])
    
    edge_index = torch.tensor(edge_index, dtype=torch.long).t().contiguous().to(device)
    x = torch.tensor(ret.emb_matrix, dtype=torch.float).to(device)
    
    pos = create_positive_pairs(G)
    neg = create_negative_pairs(pos, len(nodes))
    
    # Train GCN
    model = GNNEmbedder(x.shape[1], 256, x.shape[1]).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=0.001)
    
    print("Training GCN...")
    model.train()
    for ep in range(100):
        opt.zero_grad()
        out = model(x, edge_index)
        loss = contrastive_loss(out, pos, neg)
        loss.backward()
        opt.step()
        if ep % 10 == 0: print(f"Ep {ep} Loss {loss.item()}")
        
    # Save
    os.makedirs("models", exist_ok=True)
    with torch.no_grad():
        final = model(x, edge_index).cpu().numpy()
        
    with open("models/gcn_enhanced_embeddings.pkl", "wb") as f:
        pickle.dump({'embeddings': final}, f)
    print("Saved GCN embeddings.")

if __name__ == "__main__":
    main()
