"""Strict 70/30 Purged Walk-Forward LightGBM Retrainer for OrbitPi (Runs on Laptop).

- Extracts 100% authentic feature vectors by hooking `ai_gatekeeper.score` during causal replay
  on cached 2-3Y real cTrader candles (`07-trading-bot/.local_cache/`).
- Splits strictly chronologically: first 70% Train (recency-weighted) -> 24h purge gap -> final 30% Unseen OOS.
- Compares Current Champion (`app/models/*.json`) vs New Candidate strictly on the unseen 30% OOS.
- Exports compact pure-Python JSON trees to `.local_cache/wf_candidates/` (does NOT overwrite live models until approved).
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import lightgbm as lgb
import numpy as np

BOT_DIR = Path(__file__).resolve().parents[1]
CACHE = BOT_DIR / ".local_cache"
OUT_DIR = CACHE / "wf_candidates"
sys.path.insert(0, str(BOT_DIR))

from app.ai_gatekeeper import PureLGBMModel, ai_gatekeeper
from app.backtester import _causal_slice, _simulate_trade, _summarize_trades
from app.quant_strategy import (
    evaluate_candles,
    evaluate_usoil_ft_m5,
    evaluate_xau_london_scalper_m5,
    evaluate_xau_ny_night_m5,
    to_candles,
)


def _convert_tree(node: Dict[str, Any]) -> Any:
    if "leaf_value" in node:
        return [round(float(node["leaf_value"]), 6)]
    return [
        int(node["split_feature"]),
        round(float(node["threshold"]), 6),
        bool(node.get("default_left", True)),
        _convert_tree(node["left_child"]),
        _convert_tree(node["right_child"]),
    ]


def export_lgb_to_json(booster: lgb.Booster, name: str, num_features: int, threshold: float, out_path: Path) -> None:
    dump = booster.dump_model()
    trees = [_convert_tree(t["tree_structure"]) for t in dump["tree_info"]]
    payload = {
        "name": name,
        "num_features": num_features,
        "threshold": round(float(threshold), 3),
        "trees": trees,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")


def load_cached(name: str):
    p = CACHE / name
    if not p.is_file():
        raise FileNotFoundError(f"Missing cache file: {p}")
    return to_candles(json.loads(p.read_text(encoding="utf-8")))


def collect_raw_datasets() -> Dict[str, List[Dict[str, Any]]]:
    xau_m15 = load_cached("candles_XAUUSD_M15_1095d.json")
    xau_m5  = load_cached("candles_XAUUSD_M5_1095d.json")
    xau_h1  = load_cached("candles_XAUUSD_H1_1095d.json")
    xau_h4  = load_cached("candles_XAUUSD_H4_1155d.json")
    xau_d1  = load_cached("candles_XAUUSD_D1_1215d.json")

    oil_m5  = load_cached("candles_USOIL_M5_1095d.json")
    oil_m15 = load_cached("candles_USOIL_M15_1095d.json")
    oil_h1  = load_cached("candles_USOIL_H1_1095d.json")
    oil_h4  = load_cached("candles_USOIL_H4_1155d.json")
    oil_d1  = load_cached("candles_USOIL_D1_1215d.json")

    x_h1_ts = [c.ts + 3600 for c in xau_h1]
    x_h4_ts = [c.ts + 14400 for c in xau_h4]
    x_d1_ts = [c.ts + 86400 for c in xau_d1]
    o_m15_ts = [c.ts + 900 for c in oil_m15]
    o_h1_ts = [c.ts + 3600 for c in oil_h1]
    o_h4_ts = [c.ts + 14400 for c in oil_h4]
    o_d1_ts = [c.ts + 86400 for c in oil_d1]

    # Hook ai_gatekeeper.score to capture exact feature vectors & always pass during raw collection
    captured: Dict[str, Any] = {}
    orig_score = ai_gatekeeper.score

    def hook_score(model_name: str, features: List[float], threshold_override: Optional[float] = None):
        captured["model"] = model_name
        captured["features"] = list(features)
        return True, 0.99, 0.50

    ai_gatekeeper.score = hook_score  # type: ignore

    datasets: Dict[str, List[Dict[str, Any]]] = {
        "meta_labeling_lgb": [],
        "scalper_gatekeeper_lgb": [],
        "shadow_ny_m5_lgb": [],
        "shadow_night_sd_m5_lgb": [],
        "usoil_ft_lgb": [],
    }

    try:
        # 1. XAU Sniper M15
        i = 65
        while i < len(xau_m15) - 2:
            bar = xau_m15[i]
            dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
            captured.clear()
            sig = evaluate_candles(
                xau_m15[i - 64: i + 1], equity_usd=100.0, max_lot=0.10, now_utc=dt,
                h4_candles=_causal_slice(xau_h4, x_h4_ts, bar.ts, 65),
                d1_candles=_causal_slice(xau_d1, x_d1_ts, bar.ts, 65),
            )
            if sig.get("signal") in ("BUY", "SELL") and captured.get("model") == "meta_labeling_lgb":
                ex_i, st, _, pr = _simulate_trade(
                    xau_m15, i, sig["signal"], sig["price"], sig["sl"], sig["tp"],
                    float(sig["metrics"]["atr"]), 0.25, 96, True,
                )
                datasets["meta_labeling_lgb"].append({
                    "ts": bar.ts, "features": captured["features"], "pnl_r": pr, "y": 1 if pr > 0 else 0,
                })
                i = ex_i + 2
            else:
                i += 1

        # 2. XAU London Scalper M5 (Phase 4 golden window 09-11 UTC)
        i = 65
        while i < len(xau_m5) - 2:
            bar = xau_m5[i]
            dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
            if dt.hour in (9, 10, 11):
                captured.clear()
                sig = evaluate_xau_london_scalper_m5(
                    xau_m5[i - 64: i + 1], h1_candles=_causal_slice(xau_h1, x_h1_ts, bar.ts, 65), now_utc=dt
                )
                if sig.get("signal") in ("BUY", "SELL") and captured.get("model") == "scalper_gatekeeper_lgb":
                    ex_i, st, _, pr = _simulate_trade(
                        xau_m5, i, sig["signal"], sig["price"], sig["sl"], sig["tp"],
                        float(sig["metrics"]["atr"]), 0.25, 36, False,
                    )
                    datasets["scalper_gatekeeper_lgb"].append({
                        "ts": bar.ts, "features": captured["features"], "pnl_r": pr, "y": 1 if pr > 0 else 0,
                    })
                    i = ex_i + 2
                    continue
            i += 1

        # 3. XAU NY/Night M5 (Phase 4 pruned hours)
        i = 65
        while i < len(xau_m5) - 2:
            bar = xau_m5[i]
            dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
            if dt.hour in (13, 15, 16, 17, 18, 19, 20):
                captured.clear()
                sig = evaluate_xau_ny_night_m5(
                    xau_m5[i - 64: i + 1], h4_candles=_causal_slice(xau_h4, x_h4_ts, bar.ts, 65), now_utc=dt
                )
                mname = captured.get("model")
                if sig.get("signal") in ("BUY", "SELL") and mname in ("shadow_ny_m5_lgb", "shadow_night_sd_m5_lgb"):
                    ex_i, st, _, pr = _simulate_trade(
                        xau_m5, i, sig["signal"], sig["price"], sig["sl"], sig["tp"],
                        float(sig["metrics"]["atr"]), 0.25, 36, False,
                    )
                    datasets[mname].append({
                        "ts": bar.ts, "features": captured["features"], "pnl_r": pr, "y": 1 if pr > 0 else 0,
                    })
                    i = ex_i + 2
                    continue
            i += 1

        # 4. USOIL FT M5 (with M5 ADX >= 20 from post-mortem)
        i = 65
        while i < len(oil_m5) - 2:
            bar = oil_m5[i]
            dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
            if dt.hour in range(7, 21):
                captured.clear()
                sig = evaluate_usoil_ft_m5(
                    oil_m5[i - 64: i + 1],
                    m15_candles=_causal_slice(oil_m15, o_m15_ts, bar.ts, 65),
                    h1_candles=_causal_slice(oil_h1, o_h1_ts, bar.ts, 65),
                    h4_candles=_causal_slice(oil_h4, o_h4_ts, bar.ts, 65),
                    d1_candles=_causal_slice(oil_d1, o_d1_ts, bar.ts, 65),
                    now_utc=dt,
                )
                if sig.get("signal") in ("BUY", "SELL") and captured.get("model") == "usoil_ft_lgb":
                    m = sig.get("metrics") or {}
                    if float(m.get("adx") or 0.0) < 20.0:
                        i += 1
                        continue
                    ex_i, st, _, pr = _simulate_trade(
                        oil_m5, i, sig["signal"], sig["price"], sig["sl"], sig["tp"],
                        float(m.get("atr") or 0.0), 0.05, 36, False,
                    )
                    datasets["usoil_ft_lgb"].append({
                        "ts": bar.ts, "features": captured["features"], "pnl_r": pr, "y": 1 if pr > 0 else 0,
                    })
                    i = ex_i + 2
                    continue
            i += 1
    finally:
        ai_gatekeeper.score = orig_score  # type: ignore

    return datasets


def train_and_eval(name: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    if len(rows) < 35:
        return {"name": name, "status": "SKIPPED_LOW_SAMPLES", "total_raw": len(rows)}

    split = int(len(rows) * 0.70)
    train_rows = rows[:split]
    purge_ts = train_rows[-1]["ts"] + 86400  # 24h strict purge gap
    oos_rows = [r for r in rows[split:] if r["ts"] >= purge_ts]
    if len(oos_rows) < 10:
        return {"name": name, "status": "SKIPPED_LOW_OOS", "total_raw": len(rows), "oos_raw": len(oos_rows)}

    n_feat = len(train_rows[0]["features"])
    X_tr = np.array([r["features"] for r in train_rows], dtype=np.float32)
    y_tr = np.array([r["y"] for r in train_rows], dtype=np.int32)
    # Smooth recency weights (0.6 -> 1.8)
    w_tr = np.linspace(0.6, 1.8, len(train_rows), dtype=np.float32)

    X_oos = np.array([r["features"] for r in oos_rows], dtype=np.float32)

    # Evaluate Current Champion strictly on unseen OOS
    cur_model = ai_gatekeeper._models.get(name)
    cur_thr = 0.55 if name == "meta_labeling_lgb" else (0.50 if name == "shadow_ny_m5_lgb" else (cur_model.threshold if cur_model else 0.50))
    cur_oos_taken = [
        r for r in oos_rows
        if (cur_model is None or cur_model.predict_proba(r["features"]) >= cur_thr)
    ]
    cur_oos_stats = _summarize_trades(cur_oos_taken)
    raw_oos_stats = _summarize_trades(oos_rows)

    # Train Regularized Walk-Forward LightGBM strictly on first 70%
    params = {
        "objective": "binary",
        "metric": "binary_logloss",
        "boosting_type": "gbdt",
        "learning_rate": 0.04,
        "num_leaves": 7,
        "max_depth": 3,
        "min_child_samples": max(10, min(20, len(train_rows) // 12)),
        "subsample": 0.8,
        "subsample_freq": 1,
        "colsample_bytree": 0.8,
        "reg_alpha": 1.0,
        "reg_lambda": 2.0,
        "verbose": -1,
        "seed": 42,
    }
    dtrain = lgb.Dataset(X_tr, label=y_tr, weight=w_tr)
    booster = lgb.train(params, dtrain, num_boost_round=65)

    # Pick best threshold on TRAIN (last 30% of train as internal validation) to avoid OOS peeking!
    val_split = int(len(train_rows) * 0.70)
    val_rows = train_rows[val_split:]
    val_probs = booster.predict(np.array([r["features"] for r in val_rows], dtype=np.float32))
    best_thr = 0.50
    best_score = -999.0
    for thr in (0.48, 0.50, 0.52, 0.54, 0.56):
        taken_v = [val_rows[j] for j in range(len(val_rows)) if val_probs[j] >= thr]
        if len(taken_v) < max(5, len(val_rows) // 6):
            continue
        st_v = _summarize_trades(taken_v)
        sc = st_v["profit_factor"] * (1.0 + st_v["net_r"] / 50.0) - st_v["max_dd_r"] * 0.05
        if sc > best_score:
            best_score = sc
            best_thr = thr

    # Export to PureLGBM JSON & verify exact probability parity
    out_path = OUT_DIR / f"{name}.json"
    export_lgb_to_json(booster, name, n_feat, best_thr, out_path)
    pure_new = PureLGBMModel(out_path)
    cpp_probs = booster.predict(X_oos)
    max_diff = max(abs(pure_new.predict_proba(oos_rows[j]["features"]) - float(cpp_probs[j])) for j in range(len(oos_rows)))

    # Evaluate New Candidate strictly on unseen 30% OOS
    new_oos_taken = [r for r in oos_rows if pure_new.predict_proba(r["features"]) >= best_thr]
    new_oos_stats = _summarize_trades(new_oos_taken)

    # Champion promotion rule: higher OOS PF, positive Net R, >= 8 OOS trades, and not worse MaxDD
    promote = (
        new_oos_stats["trades"] >= 8
        and new_oos_stats["net_r"] > 0
        and new_oos_stats["profit_factor"] > cur_oos_stats["profit_factor"]
        and new_oos_stats["max_dd_r"] <= max(cur_oos_stats["max_dd_r"] + 1.0, 6.0)
    )

    return {
        "name": name,
        "status": "PROMOTE" if promote else "KEEP_CURRENT",
        "total_raw": len(rows),
        "train_n": len(train_rows),
        "oos_n": len(oos_rows),
        "parity_err": round(max_diff, 7),
        "raw_oos": raw_oos_stats,
        "current_oos": {**cur_oos_stats, "thr": cur_thr},
        "new_oos": {**new_oos_stats, "thr": best_thr},
        "candidate_path": str(out_path),
    }


def main() -> None:
    t0 = time.time()
    datasets = collect_raw_datasets()
    results = {}
    for name, rows in datasets.items():
        results[name] = train_and_eval(name, rows)
    report = {"elapsed_sec": round(time.time() - t0, 1), "models": results}
    (CACHE / "wf_retrain_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
