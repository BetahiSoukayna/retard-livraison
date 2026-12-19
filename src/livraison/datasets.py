"""Construction du jeu de TEST fixe et des jeux d'entraînement D1 / D2 / D3.

    test  : 20 % des commandes (stratifié sur le retard), FIXE pour toutes les
            versions -> les comparaisons v1 / v2 / v3 sont justes.
    D1    : commandes d'entraînement passées avant 2018.
    D2    : D1 + les commandes de 2018 (« on ajoute des exemples »).
    D3    : D2 dont 60 % des retards sont effacés et 5 % des livraisons à
            l'heure marquées en retard (simulation d'un bug de saisie).

Publication d'un jeu (ce que fait un data engineer) :
    python -m livraison.datasets test         # écrit data/test/ (une seule fois)
    python -m livraison.datasets publish D2   # remplace data/train/ par D2
    dvc add data/train && dvc push            # nouvelle version dans le stockage DVC
    git add data/train.dvc && git commit      # nouvelle RÉFÉRENCE -> réentraînement en CI
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

from livraison.build import DATE_COL, TARGET
from livraison.config import load_params, project_root

TRAIN_DIR = Path("data/train")
TEST_DIR = Path("data/test")


def split_test(orders: pd.DataFrame, params: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Sépare (pool d'entraînement, test fixe)."""
    pool, test = train_test_split(
        orders, test_size=params["data"]["test_size"], stratify=orders[TARGET],
        random_state=params["seed"],
    )
    return pool.sort_values(DATE_COL), test.sort_values(DATE_COL)


def make_dataset(name: str, pool: pd.DataFrame, params: dict) -> pd.DataFrame:
    cfg = params["data"]
    if name == "D1":
        return pool[pool[DATE_COL] < cfg["d1_end"]].copy()
    if name == "D2":
        return pool.copy()
    if name == "D3":
        d3 = pool.copy()
        rng = np.random.default_rng(params["seed"])
        noise = cfg["d3_noise"]
        late = d3.index[d3[TARGET] == 1]
        ontime = d3.index[d3[TARGET] == 0]
        d3.loc[rng.choice(late, int(len(late) * noise["flip_late_to_ontime"]), replace=False), TARGET] = 0
        d3.loc[rng.choice(ontime, int(len(ontime) * noise["flip_ontime_to_late"]), replace=False), TARGET] = 1
        return d3
    raise ValueError(f"Jeu inconnu : {name} (attendu D1, D2 ou D3)")


def _load_orders(root: Path, params: dict) -> pd.DataFrame:
    return pd.read_csv(root / params["data"]["orders_path"], parse_dates=[DATE_COL])


def write_dataset(df: pd.DataFrame, directory: Path, version: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    df.to_csv(directory / "orders.csv", index=False)
    # Le nom de version voyage AVEC les données (et donc avec leur hash DVC).
    (directory / "VERSION").write_text(version + "\n", encoding="utf-8")


def read_dataset(directory: Path) -> tuple[pd.DataFrame, str]:
    df = pd.read_csv(directory / "orders.csv", parse_dates=[DATE_COL])
    version = (directory / "VERSION").read_text(encoding="utf-8").strip()
    return df, version


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("test", help="écrit le jeu de test fixe dans data/test/")
    pub = sub.add_parser("publish", help="écrit D1, D2 ou D3 dans data/train/")
    pub.add_argument("name", choices=["D1", "D2", "D3"])
    args = ap.parse_args(argv)

    params = load_params()
    root = project_root()
    pool, test = split_test(_load_orders(root, params), params)
    if args.cmd == "test":
        write_dataset(test, root / TEST_DIR, "TEST")
        print(f"test : {len(test)} commandes, {test[TARGET].mean() * 100:.2f} % de retards")
    else:
        df = make_dataset(args.name, pool, params)
        write_dataset(df, root / TRAIN_DIR, args.name)
        print(f"{args.name} : {len(df)} commandes, {df[TARGET].mean() * 100:.2f} % de retards, "
              f"du {df[DATE_COL].min():%Y-%m-%d} au {df[DATE_COL].max():%Y-%m-%d} -> {TRAIN_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
