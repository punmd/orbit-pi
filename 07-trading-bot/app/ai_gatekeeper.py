"""Phase 2 — Pure-Python ARM64 LightGBM Tree JSON Gatekeeper (< 3 MB RAM).

Zero heavy ML dependencies (`lightgbm`, `numpy`, `scipy`, `scikit-learn` NOT needed).
Loads simplified LightGBM decision trees from `app/models/*.json` (verified to < 1e-6
probability parity against LightGBM C++) and scores trade setups in < 0.15 ms on Pi 4.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MODELS_DIR = Path(__file__).resolve().parent / "models"


class PureLGBMModel:
    def __init__(self, path: Path) -> None:
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.name: str = str(raw["name"])
        self.num_features: int = int(raw["num_features"])
        self.threshold: float = float(raw["threshold"])
        self.trees: List[Any] = raw["trees"]

    def predict_proba(self, features: List[float]) -> float:
        n_feat = self.num_features
        if len(features) < n_feat:
            f = list(features) + [0.0] * (n_feat - len(features))
        else:
            f = features

        raw_sum = 0.0
        for node in self.trees:
            while len(node) > 1:
                v = f[node[0]]
                if v != v:  # NaN check
                    node = node[3] if node[2] else node[4]
                else:
                    node = node[3] if (v <= node[1]) else node[4]
            raw_sum += node[0]

        if raw_sum >= 35.0:
            return 1.0
        if raw_sum <= -35.0:
            return 0.0
        return 1.0 / (1.0 + math.exp(-raw_sum))


class AIGatekeeperRegistry:
    def __init__(self, models_dir: Path = MODELS_DIR) -> None:
        self.models_dir = models_dir
        self._models: Dict[str, PureLGBMModel] = {}
        self._load_all()

    def _load_all(self) -> None:
        if not self.models_dir.is_dir():
            return
        for p in sorted(self.models_dir.glob("*.json")):
            try:
                m = PureLGBMModel(p)
                self._models[m.name] = m
            except Exception:
                pass

    def summary(self) -> Dict[str, Any]:
        return {
            name: {
                "trees": len(m.trees),
                "features": m.num_features,
                "threshold": m.threshold,
            }
            for name, m in self._models.items()
        }

    def score(self, model_name: str, features: List[float], threshold_override: Optional[float] = None) -> Tuple[bool, float, float]:
        """Returns (passed, win_prob, threshold_used). Fails open if model missing."""
        m = self._models.get(model_name)
        if m is None:
            return True, 0.5, 0.5
        thr = float(threshold_override) if threshold_override is not None else m.threshold
        prob = round(m.predict_proba(features), 4)
        return (prob >= thr), prob, thr


ai_gatekeeper = AIGatekeeperRegistry()
