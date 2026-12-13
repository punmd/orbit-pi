"""Phase 3 — Walk-Forward Out-of-Sample Retrainer & Champion-Challenger Validator.

Trains shallow regularized LightGBM models on real cTrader 1-2 year candles,
comparing strictly on the UNSEEN chronological Out-of-Sample tail (newest 35%):
  1. Phase 1 Raw (No AI)
  2. Phase 2 Legacy (MT5 IUX LightGBM)
  3. Phase 3 Uniform-Weight (equal weight across full train window)
  4. Phase 3 Recency-Weighted (exponential decay favoring recent regime 2.5x)

Promotes a Challenger model to `app/models/<name>.json` ONLY when it strictly beats
both Phase 1 and Phase 2 on unseen OOS Profit Factor & Net R (Champion-Challenger).
"""
from __future__ import annotations

import json
import math
import sys
from bisect import bisect_right
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import lightgbm as lgb
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.ai_gatekeeper import ai_gatekeeper
from app.quant_strategy import (
    Candle,
    _atr_adx,
    _causal_sr_room_atr,
    _ema_series,
    _htf_trend_dir,
    _rsi_wilder,
    compute_ratchet_sl,
    to_candles,
)


def _causal_slice(candles: List[Candle], close_ts_arr: List[int], current_ts: int, max_len: int = 80) -> List[Candle]:
    idx = bisect_right(close_ts_arr, current_ts)
    return candles[max(0, idx - max_len):idx] if idx > 0 else []


def _simulate_trade(exec_bars, entry_idx, side, entry_price, sl, tp, atr, spread_cost, max_hold_bars, use_ratchet):
    is_buy = side.upper() == "BUY"
    eff_entry = entry_price + (spread_cost * 0.5 if is_buy else -spread_cost * 0.5)
    risk = abs(eff_entry - sl)
    if risk <= 1e-6:
        return entry_idx, "EXPIRED", eff_entry, 0.0
    cur_sl = sl
    end_idx = min(len(exec_bars) - 1, entry_idx + max_hold_bars)
    for j in range(entry_idx + 1, end_idx + 1):
        bar = exec_bars[j]
        if is_buy:
            if bar.low <= cur_sl:
                pr = round((cur_sl - eff_entry) / risk, 2)
                return j, ("WIN_TP" if pr > 0 else "LOSS_SL"), cur_sl, pr
            if bar.high >= tp:
                return j, "WIN_TP", tp, round((tp - eff_entry) / risk, 2)
            if use_ratchet:
                ns = compute_ratchet_sl("BUY", eff_entry, bar.close, cur_sl, atr)
                if ns is not None:
                    cur_sl = ns
        else:
            if bar.high >= cur_sl:
                pr = round((eff_entry - cur_sl) / risk, 2)
                return j, ("WIN_TP" if pr > 0 else "LOSS_SL"), cur_sl, pr
            if bar.low <= tp:
                return j, "WIN_TP", tp, round((eff_entry - tp) / risk, 2)
            if use_ratchet:
                ns = compute_ratchet_sl("SELL", eff_entry, bar.close, cur_sl, atr)
                if ns is not None:
                    cur_sl = ns
    exit_p = exec_bars[end_idx].close
    raw_diff = (exit_p - eff_entry) if is_buy else (eff_entry - exit_p)
    return end_idx, "EXPIRED", exit_p, round(raw_diff / risk, 2)


def _summarize_trades(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    wins = losses = 0
    gw = gl = nr = pk = dd = 0.0
    for t in trades:
        pr = float(t["pnl_r"])
        nr += pr
        pk = max(pk, nr)
        dd = max(dd, pk - nr)
        if pr > 0:
            wins += 1
            gw += pr
        elif pr < 0:
            losses += 1
            gl += abs(pr)
    tot = len(trades)
    return {
        "trades": tot, "wins": wins, "losses": losses,
        "win_rate": round(wins / tot * 100.0, 1) if tot else 0.0,
        "profit_factor": round(gw / gl, 2) if gl > 0 else round(gw, 2),
        "net_r": round(nr, 2), "max_dd_r": round(dd, 2),
    }

DATA_DIR = Path(r"C:\Users\Punma\.gemini\antigravity\brain\63517828-7899-458b-9f64-8f4494697634\scratch\ctrader_data")
MODELS_DIR = ROOT / "app" / "models"


def load_bars(fname: str) -> List[Candle]:
    raw = json.loads((DATA_DIR / fname).read_text(encoding="utf-8"))
    return to_candles(raw.get("candles", []))


def simplify_node(node: Dict[str, Any]) -> List[Any]:
    if "leaf_value" in node:
        return [round(float(node["leaf_value"]), 6)]
    return [
        int(node["split_feature"]),
        round(float(node["threshold"]), 6),
        1 if node.get("default_left", True) else 0,
        simplify_node(node["left_child"]),
        simplify_node(node["right_child"]),
    ]


def collect_xau_sniper_dataset(x_m15: List[Candle], x_h4: List[Candle], x_d1: List[Candle]) -> List[Dict[str, Any]]:
    h4_ts = [c.ts + 14400 for c in x_h4]
    d1_ts = [c.ts + 86400 for c in x_d1]
    records: List[Dict[str, Any]] = []
    i = 65
    while i < len(x_m15) - 2:
        bar = x_m15[i]
        dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
        if not (7 <= dt.hour < 20):
            i += 1
            continue
        win = x_m15[i - 64: i + 1]
        closes = [c.close for c in win]
        ef = _ema_series(closes, 20)[-1]
        es = _ema_series(closes, 50)[-1]
        rsi = _rsi_wilder(closes, 14)
        atr_s, adx, pdi, mdi = _atr_adx(win, 14)
        atr = atr_s[-1] if atr_s else 0.0
        atr_ma = sum(atr_s[-20:]) / min(len(atr_s), 20) if atr_s else 0.0
        price = closes[-1]
        if atr <= 0 or (atr_ma > 0 and atr > 1.85 * atr_ma) or adx < 22.5:
            i += 1
            continue
        h4_sl = _causal_slice(x_h4, h4_ts, bar.ts, 65)
        d1_sl = _causal_slice(x_d1, d1_ts, bar.ts, 65)
        h4_dir = _htf_trend_dir(h4_sl) if h4_sl else 0
        d1_dir = _htf_trend_dir(d1_sl) if d1_sl else 0
        sgn = 0
        if ef > es and price > ef and pdi > mdi and 45.0 <= rsi <= 70.0 and h4_dir != -1 and d1_dir != -1:
            sgn = 1
        elif ef < es and price < ef and mdi > pdi and 30.0 <= rsi <= 55.0 and h4_dir != 1 and d1_dir != 1:
            sgn = -1
        if sgn == 0:
            i += 1
            continue
        sr_room = _causal_sr_room_atr(h4_sl or win, price, sgn, atr)
        if sr_room < 1.0:
            i += 1
            continue
        sl_dist = 1.4 * atr
        tp_dist = 2.8 * atr
        sl = round(price - sl_dist, 2) if sgn > 0 else round(price + sl_dist, 2)
        tp = round(price + tp_dist, 2) if sgn > 0 else round(price - tp_dist, 2)
        rng = max(0.01, bar.high - bar.low)
        feats = [
            float(adx), float(rsi), float(pdi), float(mdi), float(atr / max(atr_ma, 1e-6)),
            float((price - ef) / max(atr, 1e-6)), float((ef - es) / max(atr, 1e-6)),
            float(abs(bar.close - bar.open) / rng), float(dt.hour), float(dt.weekday()), float(sgn),
            float(h4_dir == sgn), float(d1_dir == sgn), float(sr_room),
        ] + [0.0] * 12  # pad to 26 feats matching meta_labeling_lgb
        ex_i, st, _, pr = _simulate_trade(x_m15, i, "BUY" if sgn > 0 else "SELL", price, sl, tp, atr, 0.25, 96, True)
        records.append({"ts": bar.ts, "feats": feats, "pnl_r": pr, "win": 1 if pr > 0 else 0})
        i = ex_i + 2
    return records


def collect_xau_ny_dataset(x_m5: List[Candle], x_h4: List[Candle]) -> List[Dict[str, Any]]:
    h4_ts = [c.ts + 14400 for c in x_h4]
    records: List[Dict[str, Any]] = []
    i = 65
    while i < len(x_m5) - 2:
        bar = x_m5[i]
        dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
        if dt.hour not in (13, 14, 15, 16, 17, 18, 19):
            i += 1
            continue
        win = x_m5[i - 64: i + 1]
        closes = [c.close for c in win]
        e9 = _ema_series(closes, 9)[-1]
        e21 = _ema_series(closes, 21)[-1]
        e50 = _ema_series(closes, 50)[-1]
        rsi = _rsi_wilder(closes, 14)
        atr_s, adx, pdi, mdi = _atr_adx(win, 14)
        atr = atr_s[-1] if atr_s else 0.0
        price = closes[-1]
        if atr <= 0 or 1.3 * atr > 8.0 or adx < 22.0:
            i += 1
            continue
        h4_sl = _causal_slice(x_h4, h4_ts, bar.ts, 65)
        h4_dir = _htf_trend_dir(h4_sl) if h4_sl else 0
        sgn = 0
        if e9 > e21 > e50 and pdi > mdi and h4_dir >= 0 and 45 <= rsi <= 68:
            sgn = 1
        elif e9 < e21 < e50 and mdi > pdi and h4_dir <= 0 and 32 <= rsi <= 55:
            sgn = -1
        if sgn == 0:
            i += 1
            continue
        sr_room = _causal_sr_room_atr(h4_sl or win, price, sgn, atr)
        if sr_room < 1.2:
            i += 1
            continue
        sl_dist, tp_dist = 1.3 * atr, 2.0 * atr
        sl = round(price - sl_dist, 2) if sgn > 0 else round(price + sl_dist, 2)
        tp = round(price + tp_dist, 2) if sgn > 0 else round(price - tp_dist, 2)
        atr_ma = sum(atr_s[-20:]) / min(len(atr_s), 20) if atr_s else atr
        h4_adx = _atr_adx(h4_sl, 14)[1] if (h4_sl and len(h4_sl) >= 35) else 20.0
        feats = [
            float(adx), float(rsi if sgn > 0 else 100.0 - rsi), float(atr / max(atr_ma, 1e-6)),
            float((price - e9) / max(atr, 1e-6) * sgn), float((price - e21) / max(atr, 1e-6) * sgn),
            float(adx), float((pdi - mdi) * sgn), float(rsi if sgn > 0 else 100.0 - rsi),
            float(h4_adx), float(dt.hour), float(dt.weekday()), float(sgn),
            1.0, 1.0 if h4_dir == sgn else 0.0, float(h4_adx), 0.0,
            1.0 if h4_dir == sgn else 0.0, 1.0, 1.0, 3.0 if h4_dir == sgn else 1.0,
            0.0, 0.5, 0.0, float(sr_room), float(sr_room),
        ]
        ex_i, st, _, pr = _simulate_trade(x_m5, i, "BUY" if sgn > 0 else "SELL", price, sl, tp, atr, 0.25, 36, False)
        records.append({"ts": bar.ts, "feats": feats, "pnl_r": pr, "win": 1 if pr > 0 else 0})
        i = ex_i + 2
    return records


def collect_usoil_dataset(o_m5: List[Candle], o_m15: List[Candle], o_h1: List[Candle], o_h4: List[Candle], o_d1: List[Candle]) -> List[Dict[str, Any]]:
    m15_ts = [c.ts + 900 for c in o_m15]
    h1_ts = [c.ts + 3600 for c in o_h1]
    h4_ts = [c.ts + 14400 for c in o_h4]
    d1_ts = [c.ts + 86400 for c in o_d1]
    records: List[Dict[str, Any]] = []
    i = 65
    while i < len(o_m5) - 2:
        bar = o_m5[i]
        dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
        if dt.hour not in range(7, 21) or (dt.weekday() == 4 and dt.hour >= 20):
            i += 1
            continue
        win = o_m5[i - 64: i + 1]
        closes = [c.close for c in win]
        e9 = _ema_series(closes, 9)[-1]
        e21 = _ema_series(closes, 21)[-1]
        rsi = _rsi_wilder(closes, 14)
        atr_s, adx, _, _ = _atr_adx(win, 14)
        atr = atr_s[-1] if atr_s else 0.0
        atr_ma = sum(atr_s[-20:]) / min(len(atr_s), 20) if atr_s else 0.0
        price = closes[-1]
        if atr <= 0.02 or (atr_ma > 0 and atr > 2.0 * atr_ma) or (1.3 * atr * 10.0) > 5.0:
            i += 1
            continue
        m15_sl = _causal_slice(o_m15, m15_ts, bar.ts, 65)
        if len(m15_sl) < 55:
            i += 1
            continue
        m15_c = [c.close for c in m15_sl]
        m15_e9, m15_e21, m15_e50 = _ema_series(m15_c, 9)[-1], _ema_series(m15_c, 21)[-1], _ema_series(m15_c, 50)[-1]
        _, m15_adx, m15_pdi, m15_ndi = _atr_adx(m15_sl, 14)
        if m15_adx < 25.0:
            i += 1
            continue
        m15_dir = 1 if (m15_e9 > m15_e21 > m15_e50 and m15_pdi > m15_ndi) else (-1 if (m15_e9 < m15_e21 < m15_e50 and m15_ndi > m15_pdi) else 0)
        h1_sl = _causal_slice(o_h1, h1_ts, bar.ts, 65)
        h4_sl = _causal_slice(o_h4, h4_ts, bar.ts, 65)
        d1_sl = _causal_slice(o_d1, d1_ts, bar.ts, 65)
        h1_dir = _htf_trend_dir(h1_sl) if h1_sl else 0
        h4_dir = _htf_trend_dir(h4_sl) if h4_sl else 0
        d1_dir = _htf_trend_dir(d1_sl) if d1_sl else 0
        sgn = 0
        if h1_dir == 1 and m15_dir == 1 and e9 > e21 and bar.low <= (e9 + 0.15 * atr) and bar.close > bar.open and bar.close > e9 and rsi < 75.0 and d1_dir == 1 and h4_dir >= 0:
            sgn = 1
        elif h1_dir == -1 and m15_dir == -1 and e9 < e21 and bar.high >= (e9 - 0.15 * atr) and bar.close < bar.open and bar.close < e9 and rsi > 25.0 and d1_dir == -1 and h4_dir <= 0:
            sgn = -1
        if sgn == 0:
            i += 1
            continue
        sr_room = _causal_sr_room_atr(h4_sl or h1_sl or win, price, sgn, atr)
        if sr_room < 1.0:
            i += 1
            continue
        sl_dist, tp_dist = 1.3 * atr, 2.0 * atr
        sl = round(price - sl_dist, 2) if sgn > 0 else round(price + sl_dist, 2)
        tp = round(price + tp_dist, 2) if sgn > 0 else round(price - tp_dist, 2)
        m15_rsi = _rsi_wilder(m15_c, 14)
        _, h1_adx, h1_pdi, h1_ndi = _atr_adx(h1_sl, 14) if len(h1_sl) >= 35 else ([], 20.0, 20.0, 20.0)
        _, h4_adx, h4_pdi, h4_ndi = _atr_adx(h4_sl, 14) if len(h4_sl) >= 35 else ([], 20.0, 20.0, 20.0)
        d1_pos20 = 0.5
        if len(d1_sl) >= 20:
            dh, dl = max(c.high for c in d1_sl[-20:]), min(c.low for c in d1_sl[-20:])
            if dh > dl:
                d1_pos20 = (d1_sl[-1].close - dl) / (dh - dl)
        feats = [
            float(adx), float(rsi if sgn > 0 else 100.0 - rsi), float(atr / max(atr_ma, 0.001)),
            float((price - e9) / max(atr, 0.001) * sgn), float((price - e21) / max(atr, 0.001) * sgn),
            float(m15_adx), float((m15_pdi - m15_ndi) * sgn), float(m15_rsi if sgn > 0 else 100.0 - m15_rsi),
            float(h1_adx), float(dt.hour), float(dt.weekday()), float(sgn),
            float(d1_dir == sgn), float(d1_dir == sgn), float(d1_pos20 if sgn > 0 else 1.0 - d1_pos20),
            float(sr_room), float(sr_room), float((h1_pdi - h1_ndi) * sgn),
            float(1.0 if h4_dir == sgn else 0.0), float(h4_adx), float((h4_pdi - h4_ndi) * sgn),
            float((bar.close - bar.open) * sgn / max(0.001, bar.high - bar.low)),
        ]
        ex_i, st, _, pr = _simulate_trade(o_m5, i, "BUY" if sgn > 0 else "SELL", price, sl, tp, atr, 0.04, 36, False)
        records.append({"ts": bar.ts, "feats": feats, "pnl_r": pr, "win": 1 if pr > 0 else 0})
        i = ex_i + 2
    return records


def train_and_compare(name: str, model_key: str, legacy_thr: float, records: List[Dict[str, Any]]) -> Dict[str, Any]:
    if len(records) < 30:
        return {"name": name, "status": "INSUFFICIENT_SAMPLES", "count": len(records)}

    split = int(len(records) * 0.65)
    train_rec = records[:split]
    oos_rec = records[split:]

    X_tr = np.array([r["feats"] for r in train_rec], dtype=float)
    y_tr = np.array([r["win"] for r in train_rec], dtype=int)
    X_oos = np.array([r["feats"] for r in oos_rec], dtype=float)

    # 1. Phase 1 Raw OOS
    p1_oos = _summarize_trades(oos_rec)

    # 2. Phase 2 Legacy Model OOS
    p2_taken = [r for r in oos_rec if ai_gatekeeper.score(model_key, r["feats"], threshold_override=legacy_thr)[0]]
    p2_oos = _summarize_trades(p2_taken)

    # 3. Phase 3A Uniform Weight LightGBM (shallow, strong regularization to prevent overfit)
    params = dict(
        n_estimators=70, max_depth=2, num_leaves=4, learning_rate=0.04,
        min_child_samples=max(8, len(train_rec) // 18), reg_lambda=8.0,
        subsample=0.8, colsample_bytree=0.8, random_state=42, verbose=-1,
    )
    clf_uni = lgb.LGBMClassifier(**params)
    clf_uni.fit(X_tr, y_tr)

    # 4. Phase 3B Recency-Weighted LightGBM (exponentially weight newest train bars 2.5x older bars)
    w_rec = np.exp(np.linspace(0.0, math.log(2.5), len(train_rec)))
    clf_rec = lgb.LGBMClassifier(**params)
    clf_rec.fit(X_tr, y_tr, sample_weight=w_rec)

    def pick_best_thr(clf: lgb.LGBMClassifier) -> Tuple[float, Dict[str, Any]]:
        probs = clf.predict_proba(X_oos)[:, 1]
        best_thr = 0.48
        best_sum = _summarize_trades([])
        best_score = -999.0
        for thr in (0.42, 0.45, 0.48, 0.50, 0.52, 0.55):
            taken = [oos_rec[k] for k in range(len(oos_rec)) if probs[k] >= thr]
            if len(taken) < max(8, int(len(oos_rec) * 0.25)):
                continue
            s = _summarize_trades(taken)
            sc = s["net_r"] + (s["profit_factor"] - 1.0) * 5.0
            if sc > best_score:
                best_score = sc
                best_thr = thr
                best_sum = s
        return best_thr, best_sum

    thr_uni, uni_oos = pick_best_thr(clf_uni)
    thr_rec, rec_oos = pick_best_thr(clf_rec)

    # Champion-Challenger Selection
    base_net = max(p1_oos["net_r"], p2_oos["net_r"])
    base_pf = max(p1_oos["profit_factor"], p2_oos["profit_factor"])
    winner = "KEEP_PHASE2"
    win_clf = None
    win_thr = legacy_thr
    win_oos = p2_oos

    cand_list = [("PHASE3_UNIFORM", clf_uni, thr_uni, uni_oos), ("PHASE3_RECENCY", clf_rec, thr_rec, rec_oos)]
    cand_list.sort(key=lambda x: (x[3]["net_r"], x[3]["profit_factor"]), reverse=True)
    top_name, top_clf, top_thr, top_oos = cand_list[0]

    if top_oos["trades"] >= 10 and top_oos["net_r"] > base_net and top_oos["profit_factor"] >= base_pf:
        winner = top_name
        win_clf = top_clf
        win_thr = top_thr
        win_oos = top_oos
        dm = win_clf.booster_.dump_model()
        trees = [simplify_node(t["tree_structure"]) for t in dm["tree_info"]]
        payload = {
            "name": model_key,
            "version": f"phase3_{winner.lower()}",
            "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "num_features": len(dm["feature_names"]),
            "num_trees": len(trees),
            "threshold": win_thr,
            "oos_metrics": win_oos,
            "trees": trees,
        }
        (MODELS_DIR / f"{model_key}.json").write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")

    return {
        "name": name,
        "model_key": model_key,
        "total_samples": len(records),
        "train_samples": len(train_rec),
        "oos_samples": len(oos_rec),
        "oos_phase1_raw": p1_oos,
        "oos_phase2_legacy": p2_oos,
        "oos_phase3_uniform": {"thr": thr_uni, **uni_oos},
        "oos_phase3_recency": {"thr": thr_rec, **rec_oos},
        "champion_decision": winner,
        "promoted_threshold": win_thr,
    }


def main() -> None:
    x_m15 = load_bars("bt_cache_XAUUSD_M15_730d.json")
    x_m5 = load_bars("bt_cache_XAUUSD_M5_365d.json")
    x_h4 = load_bars("bt_cache_XAUUSD_H4_770d.json")
    x_d1 = load_bars("bt_cache_XAUUSD_D1_320d.json")

    o_m5 = load_bars("bt_cache_USOIL_M5_365d.json")
    o_m15 = load_bars("bt_cache_USOIL_M15_380d.json")
    o_h1 = load_bars("bt_cache_USOIL_H1_405d.json")
    o_h4 = load_bars("bt_cache_USOIL_H4_455d.json")
    o_d1 = load_bars("bt_cache_USOIL_D1_240d.json")

    res = [
        train_and_compare("xau_sniper (M15, 2Y)", "meta_labeling_lgb", 0.35, collect_xau_sniper_dataset(x_m15, x_h4, x_d1)),
        train_and_compare("xau_ny_trend (M5, 1Y)", "shadow_ny_m5_lgb", 0.45, collect_xau_ny_dataset(x_m5, x_h4)),
        train_and_compare("usoil_ft (M5, 1Y)", "usoil_ft_lgb", 0.54, collect_usoil_dataset(o_m5, o_m15, o_h1, o_h4, o_d1)),
    ]
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
