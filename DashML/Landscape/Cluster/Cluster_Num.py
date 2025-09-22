import os
import sys
import re
import math
import numpy as np
import pandas as pd

from pathlib import Path
import matplotlib
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg

from scipy.cluster.hierarchy import dendrogram, linkage, cophenet, fcluster
from sklearn.cluster import AgglomerativeClustering, KMeans
from sklearn.metrics import silhouette_score
from scipy.spatial.distance import pdist, squareform
from scipy.spatial import distance


#### Get Average Number of Optimal Clusters for Predictions ####


pd.set_option("display.max_columns", None)
pd.set_option("display.max_rows", None)

save_path: Path | None = None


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
def distancematrix_modes(df, seq="hcv"):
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


def distancematrix_means(df, seq="hcv"):
    ##### Compute Distance Between Reads #####

    # reactivity kmeans distance
    dx = df.sort_values(by=["read_id", "position"])
    read_list = dx["read_id"].unique()
    dx = (
        dx.pivot(index=["read_id"], columns="position", values="Reactivity")
        .rename_axis(columns=None)
        .reset_index()
    )
    dx.fillna(value=0, inplace=True)
    dx = dx.drop(columns=["read_id"])

    ## create matrix for euclidean distance
    reads = dx.to_numpy()
    # mm = np.divide(mm, np.linalg.norm(mm))

    ## calculate distances
    distk = distance.cdist(reads, reads, "euclidean")

    return distk, reads, read_list


def optimal_dendrogram(
    X, seq, tit, linkage_method="complete", threshold="auto", percent=0.2
):
    distance_matrix = pdist(X)
    Z = linkage(distance_matrix, method=linkage_method)

    with matplotlib.rc_context({"font.size": 9}):
        fig = Figure(figsize=(8, 5), dpi=100)
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(111)
        dendrogram(Z, ax=ax)

        # special percent tweak for kmeans titles
        if "kmeans" in (tit or "").lower():
            percent = 0.45

        if threshold == "auto":
            max_height = float(np.max(Z[:, 2]))
            threshold_val = percent * max_height
            num_clusters = int(np.sum(Z[:, 2] > threshold_val) + 1)
            ax.axhline(
                y=threshold_val,
                color="r",
                linestyle="--",
                label=f"{int(percent * 100)}% Height = {threshold_val:.2f}",
            )
            ax.legend()
            print(
                f"Estimated number of clusters at {percent * 100}% height threshold: {num_clusters}"
            )
        elif isinstance(threshold, (int, float)):
            threshold_val = float(threshold)
            num_clusters = int(np.sum(Z[:, 2] > threshold_val) + 1)
            ax.axhline(
                y=threshold_val,
                color="r",
                linestyle="--",
                label=f"Threshold = {threshold_val:g}",
            )
            ax.legend()
            print(
                f"Estimated number of clusters at threshold {threshold_val}: {num_clusters}"
            )
        else:
            threshold_val = None
            num_clusters = None

        ax.set_title("Dendrogram")
        ax.set_xlabel("Read Index")
        ax.set_ylabel("Distance")

        assert save_path is not None, "save_path is not set"
        img_path = save_path + f"{seq}{tit}_dendrogram.png"
        fig.tight_layout()
        fig.savefig(img_path, dpi=300, bbox_inches="tight")
        fig.clear()
        del fig

    return str(img_path), num_clusters, threshold_val


def get_optimal_clusters(X, seq, read_list, tit, plot=False):
    """
    Returns (img_sil, img_wss).
    """
    s_scores = []
    c_scores = []
    wss_values = []

    n_samples = len(X)
    k_max = min(50, n_samples)

    # Range starts at 2 clusters
    for k in range(2, max(3, k_max)):  # ensure at least try k=2
        model = AgglomerativeClustering(
            n_clusters=k,
            linkage="complete",
            metric="precomputed",
            compute_distances=True,
            compute_full_tree=True,
            distance_threshold=None,
        )
        labels = model.fit_predict(X)
        k_found = int(labels.max()) + 1
        c_scores.append(k_found)

        # Silhouette score:
        if k_found >= 2 and (k < len(np.unique(labels)) < len(X)):
            try:
                sil = silhouette_score(X, labels, metric="hamming")
            except Exception:
                sil = float("nan")
        else:
            sil = float("nan")
        s_scores.append(sil)

        # Total Within-Cluster Sum of Squares (approximate in distance space):
        # Move back to a rough feature embedding via classical MDS is ideal,
        # but to keep parity we approximate using mean of cluster distances.
        wss = 0.0
        for c in np.unique(labels):
            idx = labels == c
            if idx.sum() > 1:
                D = X[np.ix_(idx, idx)]
                # sum of squared distances to "centroid" approximated by mean
                mu = D.mean(axis=0)
                wss += np.sum((D - mu) ** 2)
        wss_values.append(wss)

    print("Silhouette Score points:", len(s_scores), "WSS points:", len(wss_values))

    img_sil = None
    img_wss = None
    best_k = None

    if plot:
        assert save_path is not None, "save_path is not set"
        # Plot Silhouette elbow
        with matplotlib.rc_context({"font.size": 9}):
            fig1 = Figure(figsize=(6, 4), dpi=100)
            FigureCanvasAgg(fig1)
            ax1 = fig1.add_subplot(111)
            ax1.plot(c_scores, s_scores, marker="o", label="Silhouette Score")
            ax1.set_title("Elbow Method using Silhouette Score")
            ax1.set_xlabel("Number of Clusters")
            ax1.set_ylabel("Score")
            if np.isfinite(np.nanmax(s_scores)):
                best_k = c_scores[int(np.nanargmax(s_scores))]
                ax1.axvline(best_k, linestyle="--", color="r", label=f"Best k={best_k}")
                ax1.legend()
            img_sil = save_path + seq + tit + "_Silhouette.png"
            fig1.tight_layout()
            fig1.savefig(img_sil, dpi=300, bbox_inches="tight")
            fig1.clear()
            del fig1

        # Plot WSS elbow
        with matplotlib.rc_context({"font.size": 9}):
            fig2 = Figure(figsize=(6, 4), dpi=100)
            FigureCanvasAgg(fig2)
            ax2 = fig2.add_subplot(111)
            ax2.plot(c_scores, wss_values, marker="*", label="WSS")
            ax2.set_title("Elbow Method using WSS")
            ax2.set_xlabel("Number of Clusters")
            ax2.set_ylabel("Score")
            if len(wss_values) > 1 and np.isfinite(np.nanmin(wss_values)):
                elbow_k = c_scores[int(np.nanargmin(wss_values))]
                ax2.axvline(
                    elbow_k, linestyle="--", color="r", label=f"Elbow k={elbow_k}"
                )
                ax2.legend()
            img_wss = save_path + seq + tit + "_WSS.png"
            fig2.tight_layout()
            fig2.savefig(img_wss, dpi=300, bbox_inches="tight")
            fig2.clear()
            del fig2

    return img_sil, img_wss


def den_array(df, plot=True):
    seq = str(df["contig"].unique())
    seq = re.sub("\[|\]|\\s|\\n+|'|\"", "", seq)
    ####### evaluate clusters

    ### modes
    tit = "_hamming_" + str(df["LID"].unique())
    distk, reads, read_list = distancematrix_modes(df, seq=seq)
    img_sil, img_wss = get_optimal_clusters(
        X=distk, read_list=read_list, seq=seq, tit=tit, plot=plot
    )
    optimal_dendrogram(X=distk, seq=seq, tit=tit)

    #### means
    tit = "_kmeans_" + str(df["LID"].unique())
    distk, reads, read_list = distancematrix_means(df, seq=seq)
    # evaluate clusters
    img_sil_k, img_wss_k = get_optimal_clusters(
        X=distk, read_list=read_list, seq=seq, tit=tit, plot=plot
    )
    optimal_dendrogram(X=distk, seq=seq, tit=tit)

    del df
    return img_sil_k, img_wss_k
