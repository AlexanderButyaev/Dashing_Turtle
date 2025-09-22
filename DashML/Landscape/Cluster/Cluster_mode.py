import os
import sys
import re
import math
import numpy as np
import pandas as pd
import matplotlib
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
import seaborn as sns
from scipy.cluster.hierarchy import dendrogram, linkage, cophenet, fcluster
from sklearn.cluster import AgglomerativeClustering, KMeans
from sklearn.metrics import silhouette_score
from scipy.spatial.distance import pdist, squareform
from scipy.spatial import distance
from kmodes.kmodes import KModes
import DashML.Database_fx.Insert_DB as dbins


pd.set_option("display.max_columns", None)
pd.set_option("display.max_rows", None)

save_path = None


# reactivity format for RNAcofold
def scale_reactivities(reactivities):
    try:
        rmin = float(np.nanmin(reactivities))
        rmax = float(np.nanmax(reactivities))
        smin, smax = 0.0, 2.0

        reactivities = ((reactivities - rmin) / (rmax - rmin)) * (smax - smin) + smin
    except ValueError:  # raised if `y` is empty.
        pass
    return reactivities


# Create linkage matrix and then plot the dendrogram
def distancematrix(df, seq="hcv"):
    ##### Compute Distance Between Reads #####

    # reactivity kmode hamming
    dx = df.sort_values(by=["read_id", "position"])
    read_list = dx["read_id"].unique()
    dx = (
        dx.pivot(index=["read_id"], columns="position", values="Predict")
        .rename_axis(columns=None)
        .reset_index()
    )
    dx.fillna(value=0, inplace=True)
    dx = dx.drop(columns=["read_id"])
    mm = dx.to_numpy()

    # clustermap
    ham = distance.cdist(mm, mm, "hamming")
    # ham = np.divide(ham,np.linalg.norm(ham))
    # print(ham)
    return ham, mm, read_list


def plot_dendrogram(model, **kwargs):
    # Create linkage matrix and then plot the dendrogram

    # create the counts of samples under each node
    counts = np.zeros(model.children_.shape[0])
    n_samples = len(model.labels_)
    for i, merge in enumerate(model.children_):
        current_count = 0
        for child_idx in merge:
            if child_idx < n_samples:
                current_count += 1  # leaf node
            else:
                current_count += counts[child_idx - n_samples]
        counts[i] = current_count

    linkage_matrix = np.column_stack(
        [model.children_, model.distances_, counts]
    ).astype(float)

    # Plot the corresponding dendrogram
    dendrogram(linkage_matrix, **kwargs)


def get_clusters(X, seq, read_list, tit, clust_num, plot=False):
    # Heirarchical Clustering
    model = AgglomerativeClustering(
        n_clusters=clust_num,
        linkage="complete",
        metric="precomputed",
        compute_distances=True,
        compute_full_tree=True,
    ).fit(X)

    df = pd.DataFrame({"read_id": read_list, "cluster": model.labels_})

    img_path = None
    if plot:
        assert save_path is not None, "save_path is not set"
        img_path = save_path + seq + tit + "_dendrogram.png"

        # OO Matplotlib (no pyplot)
        with matplotlib.rc_context({"font.size": 9}):
            fig = Figure(figsize=(10, 7), dpi=100)
            FigureCanvasAgg(fig)
            ax = fig.add_subplot(111)
            ax.set_title("Hamming Hierarchical Clustering Dendrogram")
            ax.set_xlabel("Number of points in node (or index of point).")
            plot_dendrogram(model, truncate_mode="level", p=5, ax=ax)
            fig.tight_layout()
            fig.savefig(img_path, dpi=600, bbox_inches="tight")
            fig.clear()
            del fig

    return df, img_path


# hybrid correlation matrix using distance instance of correlation
def clustermap(X, seq="HCV", tit="Hamming"):
    # cannot contain nan
    X = np.nan_to_num(X)

    # Linkages from distance matrix
    z_col = linkage(np.transpose(squareform(X)), method="complete")
    print(z_col.shape)
    z_row = linkage(squareform(X), method="complete")
    print(z_row.shape)

    assert save_path is not None, "save_path is not set"
    out = save_path + seq + tit + "_clustermap.png"

    # Seaborn without pyplot; save via ClusterGrid
    g = sns.clustermap(data=X, row_linkage=z_row, col_linkage=z_col, figsize=(8, 8))
    g.ax_heatmap.set_ylabel("Distance (Min-Max)")
    g.savefig(out, dpi=600)
    g.figure.clear()
    return str(out)


def corrmatrix(seq="HCV", data=None, tit="Hamming"):
    assert data is not None, "data must be provided"
    assert save_path is not None, "save_path is not set"
    img_path = save_path + seq + tit + "_read_corr_matrix.png"
    with matplotlib.rc_context({"font.size": 9}):
        fig = Figure(figsize=(8, 6), dpi=600)
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(111)
        sns.heatmap(np.corrcoef(data), ax=ax)
        ax.set_xlabel("Reads")
        ax.set_ylabel("Reads")
        ax.set_title("Hamming Read Correlations")
        fig.tight_layout()
        fig.savefig(img_path, dpi=600, bbox_inches="tight")
        fig.clear()
        del fig

    return img_path


#### kmode to get centroids ####
def get_centroids(data, clusters, seq):
    # set cluster labels to reads
    df = data.merge(clusters, on=["read_id"], how="left")
    df["method"] = "hamming"
    seq_ids = df["LID"].unique().flatten()
    # save all clusters
    dbins.insert_clusters(df, seq_ids)
    df_centroid = pd.DataFrame(columns=["LID", "cluster", "position", "centroid"])
    seqlen = int(df["position"].max())
    for i in clusters["cluster"].unique():
        dt = df.loc[df["cluster"] == i]
        lids = dt["LID"].unique()
        dt = dt[["read_id", "position", "Predict"]]
        dt = dt.sort_values(by=["read_id", "position"])
        dt = (
            dt.pivot(index=["read_id"], columns="position", values="Predict")
            .rename_axis(columns=None)
            .reset_index()
        )
        dt.fillna(value=0, inplace=True)
        dt.drop(columns=["read_id"], inplace=True)
        X = dt.to_numpy()
        # get kmeans for all reads in cluster
        km = KModes(n_clusters=1, init="Huang", n_init=5, verbose=0).fit(X)
        # unique, counts = np.unique(km.cluster_centroids_, return_counts=True)
        # print(unique, counts)
        for lid in lids:
            df_centroid = pd.concat(
                [
                    df_centroid,
                    pd.DataFrame(
                        {
                            "LID": lid,
                            "cluster": i,
                            "position": np.arange(0, seqlen + 1),
                            "centroid": np.array(km.cluster_centroids_).flatten(),
                        }
                    ),
                ]
            )
    df_centroid["method"] = "hamming"
    df_centroid["contig"] = re.sub("\[|\]|\\s|\\n+|'|\"", "", seq)
    # save centroids
    dbins.insert_centroids(df_centroid, seq_ids)
    return


###### Heatmap of Reads Against Summed Reactivity Across different Metrics ######
def heatmap(df, seq, tit):
    assert save_path is not None, "save_path is not set"
    img_path = save_path + seq + tit + "_heatmap.png"

    df = df[["position", "contig", "read_id", "Reactivity"]]
    result = df.pivot(index="position", columns="read_id", values="Reactivity")
    seq_len = len(df["position"].unique())

    with matplotlib.rc_context({"font.size": 10}):
        fig = Figure(figsize=(60, 60), dpi=300)
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(111)

        sns.heatmap(result, cmap="crest", yticklabels=range(0, seq_len), ax=ax)
        ax.tick_params(axis="x", labelsize=10)
        ax.tick_params(axis="y", labelsize=10)
        ax.set_xlabel("Read Number", fontsize=100, weight="bold")
        ax.set_ylabel("Position", fontsize=100, weight="bold")
        ax.set_title(f"{seq} Reactivity", fontsize=100, weight="bold")

        fig.tight_layout()
        fig.savefig(img_path, dpi=300, bbox_inches="tight")
        fig.clear()
        del fig

    return str(img_path)


def den_array(df, clust_num, plot=True):
    tit = "_hamming_" + str(df["LID"].unique())
    seq = str(df["contig"].unique())
    seq = re.sub("\[|\]|\\s|\\n+|'|\"", "", seq)
    distk, reads, read_list = distancematrix(df, seq=seq)
    clusters, img_path_dend = get_clusters(
        X=distk, read_list=read_list, seq=seq, tit=tit, plot=plot, clust_num=clust_num
    )
    # centroids
    get_centroids(data=df, clusters=clusters, seq=seq)
    if plot:
        img_path_heatmap = heatmap(df, seq, tit)
        # get ordered similarity from most to least similar for clusters
        clustermap(distk, seq=seq, tit=tit)
        # correlation between reads
        img_corr = corrmatrix(seq=seq, data=reads, tit=tit)
        return img_path_dend, img_path_heatmap, img_corr
    del df
    return None
