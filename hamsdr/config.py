"""Persistent settings in ~/.hamsdr/config.json."""
import json, os

DIR = os.path.join(os.path.expanduser("~"), ".hamsdr")
PATH = os.path.join(DIR, "config.json")
REC_DIR = os.path.join(DIR, "recordings")

DEFAULTS = {
    "device": "", "freq": 7074000.0, "mode": "USB", "sample_rate": 2304000,
    "gr": 40, "lna": 0, "volume": 0.6, "step": 100, "region": "US", "license": "All frequencies", "lock_tuning": False,
    "omnirig": {"enabled": False, "rig": 1, "follow": True, "control": True},
    "audio_device": None, "cw_pitch": 600, "cal_db": -55.0, "was_running": False,
    "autoscale_band": True, "focus": {"voice": True, "cw": True, "data": True}, "agc_target_db": -3, "wf_palette": "Classic", "trace_color": "Cyan", "theme": "Dark", "rec_dir": "", "trace_smooth": 40, "split": 40, "dx": {"hide_us": True, "band_only": False}, "ref_db": -30, "range_db": 90,
    "fft_size": 16384, "avg_mode": "video", "avg_n": 4,
    "ai_nr": {"enabled": False, "strength": 100, "model": "GTCRN (fast)", "auto_level": True}, "span": 0, "agc": "Med",
    "window": {}, "ui": {}, "base_frac": None, "wf_off": None, "noise_clip_db": 3, "band_base": {},
    "band_stack": {}, "memories": [],
    "station": {"call": "", "grid": "", "name": "", "qth": "", "power": ""},
}


def load():
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        with open(PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def save(cfg):
    os.makedirs(DIR, exist_ok=True)
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=1)
    os.replace(tmp, PATH)
