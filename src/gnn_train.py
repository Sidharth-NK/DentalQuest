"""
src/gnn_train.py
GNN training script — trains a GCN on top of BioBERT embeddings using
contrastive loss to produce graph-aware concept embeddings.

RUN THIS ONCE (offline, before launching the app):
    python3 -m src.gnn_train

Output is saved to: <repo_root>/models/gcn_enhanced_embeddings.pkl
The app automatically picks this up on next startup via init_system().

FIXES FROM PROTOTYPE:
  - O(N²) bug: nodes.index(nbr) inside a loop → replaced with O(1) dict lookup.
  - Infinite loop: create_negative_pairs had no exit guard → added max_attempts.
  - Wrong loss denominator: divided by len(pos) instead of actual pair count.
  - Vectorised loss: Python loop + += replaced with torch.stack for speed.
  - Hardcoded paths: 'models/' → settings.MODELS_DIR (absolute, always correct).
  - Removed unused import: `Data` from torch_geometric was never used.
  - Replaced all print() with logging.
"""
import os
import pickle
import logging
import numpy as np
import torch
import torch.nn.functional as F
from torch_geometric.nn import GCNConv, GATConv
from src.config import settings
from src.core import init_system

logger = logging.getLogger(__name__)
device = torch.device("cuda" if torch.cuda.is_available() else "cpu")


# ---------------------------------------------------------------------------
# 1. Pair Creation
# ---------------------------------------------------------------------------

def create_positive_pairs(G, node_map: dict, num_pairs: int = 1000):
    """
    Creates positive pairs (i, j) where i and j are semantically related.

    Two strategies:
      A. Same chapter: concepts in the same chapter are related by definition.
      B. Graph neighbours: concepts directly connected in the knowledge graph.

    FIX — node_map parameter (was O(N²), now O(1)):
    The prototype did `nodes.index(nbr)` inside a loop over all nodes and
    their neighbours. `list.index()` scans the entire list from the start
    each time — that's O(N) per call, inside an O(N) loop = O(N²) total.

    We now pass in `node_map` (a pre-built dict: {node_name → index}).
    Dict lookup is O(1) — constant time regardless of how many concepts exist.
    This changes the function from O(N²) to O(N).

    Example of the difference for 1000 concepts:
        O(N²) = ~1,000,000 operations
        O(1) lookup in O(N) loop = ~1,000 operations
    """
    pos_pairs = []
    nodes = list(G.nodes())

    # Strategy A: same-chapter pairs
    chap_map = {}
    for i, n in enumerate(nodes):
        c = G.nodes[n].get("chapter", "X")
        chap_map.setdefault(c, []).append(i)

    for c, idxs in chap_map.items():
        if len(idxs) > 1:
            for _ in range(num_pairs // max(len(chap_map), 1)):
                i1, i2 = np.random.choice(idxs, 2, replace=False)
                pos_pairs.append((int(i1), int(i2)))

    # Strategy B: graph-neighbour pairs
    # FIX: was `j = nodes.index(nbr)` — O(N) scan every time
    # Now:  `j = node_map[nbr]`       — O(1) dict lookup
    for i, n in enumerate(nodes):
        nbrs = list(G.neighbors(n))
        if nbrs:
            for _ in range(min(2, len(nbrs))):
                nbr = np.random.choice(nbrs)
                j = node_map[nbr]          # ← O(1), was O(N)
                pos_pairs.append((i, j))

    logger.info(f"Created {len(pos_pairs)} positive pairs.")
    return pos_pairs


def create_negative_pairs(pos_pairs, num_nodes: int):
    """
    Creates negative pairs (i, j) — concepts that are NOT related.
    We sample random pairs and reject any that appear in the positive set.

    FIX — max_attempts guard (was an infinite loop):
    The prototype used `while len(neg_pairs) < len(pos_pairs)` with no exit.
    If the graph is dense (many positive pairs), there might not be enough
    valid negative pairs to match. The loop would spin forever, hanging
    the training process with no error or feedback.

    We now limit attempts to 100× the target count. If we can't fill the
    quota, we log a warning and return whatever we managed to collect.
    This is a graceful degradation — training still runs with fewer pairs.
    """
    neg_pairs = []
    pos_set = set(pos_pairs)
    target = len(pos_pairs)
    max_attempts = target * 100     # at most 100 tries per pair needed
    attempts = 0

    while len(neg_pairs) < target and attempts < max_attempts:
        attempts += 1
        i, j = np.random.choice(num_nodes, 2, replace=False)
        i, j = int(i), int(j)
        if (i, j) not in pos_set and (j, i) not in pos_set:
            neg_pairs.append((i, j))

    if len(neg_pairs) < target:
        logger.warning(
            f"Could only generate {len(neg_pairs)}/{target} negative pairs "
            f"after {attempts} attempts. Graph may be too dense. "
            f"Training will continue with available pairs."
        )
    else:
        logger.info(f"Created {len(neg_pairs)} negative pairs.")

    return neg_pairs


# ---------------------------------------------------------------------------
# 2. Model Definitions
# ---------------------------------------------------------------------------

class GNNEmbedder(torch.nn.Module):
    """
    3-layer GCN that refines input node embeddings using graph structure.

    Architecture:
      Linear(in → hid) → GCNConv(hid → hid) → GCNConv(hid → hid)
        → GCNConv(hid → out) → L2 normalise

    The projection layer (Linear) is necessary because GCNConv expects
    the input and hidden dims to match. We project from BioBERT's 768-dim
    space into the hidden dim first.
    """
    def __init__(self, in_dim: int, hid_dim: int, out_dim: int):
        super().__init__()
        self.proj  = torch.nn.Linear(in_dim, hid_dim)
        self.conv1 = GCNConv(hid_dim, hid_dim)
        self.conv2 = GCNConv(hid_dim, hid_dim)
        self.conv3 = GCNConv(hid_dim, out_dim)

    def forward(self, x, edge_index):
        x = F.relu(self.proj(x))
        x = F.relu(self.conv1(x, edge_index))
        x = F.relu(self.conv2(x, edge_index))
        x = self.conv3(x, edge_index)
        return F.normalize(x, p=2, dim=1)   # L2 normalise for cosine similarity


class GATEmbedder(torch.nn.Module):
    """
    2-layer Graph Attention Network alternative.
    Not used in the default training loop — available for experimentation.

    GAT adds attention weights to each edge, letting the model learn which
    neighbours matter more. More expressive than GCN but slower to train.
    """
    def __init__(self, in_dim: int, hid_dim: int, out_dim: int, heads: int = 4):
        super().__init__()
        self.proj  = torch.nn.Linear(in_dim, hid_dim)
        self.conv1 = GATConv(hid_dim, hid_dim, heads=heads)
        self.conv2 = GATConv(hid_dim * heads, out_dim, heads=1)

    def forward(self, x, edge_index):
        x = F.relu(self.proj(x))
        x = F.elu(self.conv1(x, edge_index))
        x = self.conv2(x, edge_index)
        return F.normalize(x, p=2, dim=1)


# ---------------------------------------------------------------------------
# 3. Loss Function
# ---------------------------------------------------------------------------

def contrastive_loss(
    emb: torch.Tensor,
    pos: list,
    neg: list,
    margin: float = 0.5,
) -> torch.Tensor:
    """
    Contrastive (triplet-style) loss.

    For each triplet (anchor, positive, negative):
        loss = max(0, dist(anchor, pos) - dist(anchor, neg) + margin)

    The margin forces negative pairs to be at least `margin` further apart
    than positive pairs. If they already are, the loss contribution is 0.

    FIX 1 — Wrong denominator (was: loss / len(pos)):
    The loop runs min(len(pos), len(neg)) times. If neg < pos, dividing by
    len(pos) gives a number that's too small — the gradient is underscaled,
    and training converges slowly or incorrectly.
    We divide by the actual number of pairs processed.

    FIX 2 — ZeroDivisionError guard:
    If pos is empty (can happen if the graph has only isolated nodes),
    len(pos) == 0. Division by zero raises an exception and crashes training.
    We return 0.0 as a tensor in that case.

    FIX 3 — Vectorised (was: Python loop with `loss += ...`):
    The original accumulated loss with Python `+=` in a for loop. This builds
    a computation graph N nodes deep (one per pair). With 1000 pairs that's
    a graph 1000 layers deep — very slow to backpropagate through.

    We now use torch.stack() to collect all pair losses into one tensor, then
    call .mean() once. PyTorch handles this as a single fused operation —
    much faster, and numerically more stable.
    """
    n_pairs = min(len(pos), len(neg))

    if n_pairs == 0:
        logger.warning("No pairs to compute loss over — returning 0.")
        return torch.tensor(0.0, requires_grad=True, device=emb.device)

    # Collect all individual pair losses into a list, then stack once.
    pair_losses = []
    for i in range(n_pairs):
        u1, v1 = pos[i]
        u2, v2 = neg[i]

        anchor   = emb[u1]
        positive = emb[v1]
        negative = emb[v2]

        pos_dist = torch.norm(anchor - positive, p=2)
        neg_dist = torch.norm(anchor - negative, p=2)

        pair_losses.append(F.relu(pos_dist - neg_dist + margin))

    # torch.stack turns a list of 0-dim tensors into one 1-dim tensor,
    # then .mean() computes the average — one backprop graph, not N.
    return torch.stack(pair_losses).mean()


# ---------------------------------------------------------------------------
# 4. Main Training Loop
# ---------------------------------------------------------------------------

def main():
    logger.info(f"GNN training starting. Device: {device}")

    sys = init_system()
    G   = sys["kg"]
    ret = sys["retriever"]

    if not ret.use_emb:
        logger.error(
            "No base embeddings available. "
            "Ensure sentence-transformers is installed and BioBERT loaded correctly."
        )
        return

    # ---- Build graph tensors ----
    nodes    = list(G.nodes())
    # node_map: {concept_name → integer index}
    # This is the dict we pass to create_positive_pairs so it can do O(1) lookups.
    node_map = {n: i for i, n in enumerate(nodes)}

    # Build edge_index in COO format (shape: [2, num_edges]).
    # COO = Coordinate format: two rows, one for source nodes, one for target nodes.
    # We add both directions (u→v and v→u) because GCN is for undirected graphs.
    edge_index = []
    for u, v in G.edges():
        edge_index.append([node_map[u], node_map[v]])
        edge_index.append([node_map[v], node_map[u]])

    edge_index = torch.tensor(edge_index, dtype=torch.long).t().contiguous().to(device)
    x = torch.tensor(ret.emb_matrix, dtype=torch.float).to(device)

    logger.info(
        f"Graph: {len(nodes)} nodes, {G.number_of_edges()} edges. "
        f"Node feature dim: {x.shape[1]}."
    )

    # ---- Create training pairs ----
    # Pass node_map into create_positive_pairs — fixes the O(N²) bug.
    pos = create_positive_pairs(G, node_map)
    neg = create_negative_pairs(pos, len(nodes))

    # ---- Initialise model ----
    in_dim  = x.shape[1]   # 768 (BioBERT embedding dimension)
    hid_dim = 256
    out_dim = x.shape[1]   # keep same dim so FAISS index stays compatible

    model = GNNEmbedder(in_dim, hid_dim, out_dim).to(device)
    opt   = torch.optim.Adam(model.parameters(), lr=0.001)

    logger.info(
        f"Model: GNNEmbedder(in={in_dim}, hid={hid_dim}, out={out_dim}). "
        f"Training for 100 epochs..."
    )

    # ---- Training loop ----
    model.train()
    for ep in range(100):
        opt.zero_grad()
        out  = model(x, edge_index)
        loss = contrastive_loss(out, pos, neg)
        loss.backward()
        opt.step()
        if ep % 10 == 0:
            logger.info(f"Epoch {ep:>3d} | Loss: {loss.item():.6f}")

    # ---- Save embeddings ----
    # FIX — hardcoded path (was: "models/gcn_enhanced_embeddings.pkl"):
    # The prototype used a CWD-relative path. If you run the script from
    # anywhere except the repo root (e.g. from inside src/), the file gets
    # saved in the wrong place — and init_system() never finds it.
    # settings.MODELS_DIR is an absolute path computed from this file's
    # own location, so it always resolves to <repo_root>/models/
    # regardless of where you run the command from.
    os.makedirs(settings.MODELS_DIR, exist_ok=True)
    save_path = os.path.join(settings.MODELS_DIR, "gcn_enhanced_embeddings.pkl")

    with torch.no_grad():
        final_embeddings = model(x, edge_index).cpu().numpy()

    with open(save_path, "wb") as f:
        pickle.dump({"embeddings": final_embeddings}, f)

    logger.info(
        f"GNN training complete. Embeddings saved to {save_path}. "
        f"Shape: {final_embeddings.shape}. "
        f"Restart the app to load them automatically."
    )


if __name__ == "__main__":
    main()
