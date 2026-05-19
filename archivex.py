"""
ArchiveX v5.5 — by Jeyren.MPG
Dark industrial file sorter — CustomTkinter UI.
"""

import customtkinter as ctk
import tkinter as tk
from tkinter import filedialog
import json, os, shutil, uuid, time, threading
try:
    from PIL import Image, ImageTk
    _PIL_OK = True
except ImportError:
    _PIL_OK = False
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
import sys

CONFIG_FILE = Path(os.path.expanduser("~")) / ".archivex_config.json"

COLORS = {
    "bg": "#0d0f11", "surface": "#13161a", "panel": "#181c21",
    "border": "#252b33", "border2": "#2e3640",
    "accent": "#00c2ff", "accent2": "#0077ff",
    "success": "#00e676", "warn": "#ffb300", "error": "#ff3d57",
    "text": "#e8edf2", "muted": "#5a6470", "muted2": "#8a949e",
    "sobre": "#5aabff", "ignorado": "#4a5260",
    "run_stop": "#cc2200", "sim": "#ff9500",
}
DEFAULT_EXTENSIONS = [".mp4"]
FONT_SIZES = {"Pequeño": 10, "Normal": 13, "Grande": 16}
_fs = 13   # log font size (changes with setting)
_UI = 13   # UI font size (fixed)

def mono(size=None, bold=False):
    return ctk.CTkFont(family="Courier New", size=size if size is not None else _UI,
                       weight="bold" if bold else "normal")
def sans(size=None, bold=False):
    return ctk.CTkFont(family="Segoe UI", size=size if size is not None else _UI,
                       weight="bold" if bold else "normal")

def load_config():
    d = {"source":"","workers":3,"rules":[],"include_folders":False,
         "extensions":DEFAULT_EXTENSIONS,"simulation":False,
         "save_log":False,"log_folder":"","sort_order":"date","font_size":"Normal"}
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE,"r",encoding="utf-8") as f:
                d.update(json.load(f))
        except Exception: pass
    return d

def save_config(cfg):
    try:
        with open(CONFIG_FILE,"w",encoding="utf-8") as f:
            json.dump(cfg,f,ensure_ascii=False,indent=2)
    except Exception: pass

# ── MOTOR ────────────────────────────────────────────────────────────────────
def atomic_move(src: Path, dst_dir: Path, simulate=False):
    dst = dst_dir / src.name
    if simulate:
        if dst.exists():
            try:
                tag = "SIMULADO"
                act = "OMITIDO" if src.stat().st_size==dst.stat().st_size else "SOBREESCRITO"
                return tag, f"{src.name} — [SIM] sería {act} → ...\\{dst_dir.name}"
            except OSError: pass
        return "SIMULADO", f"{src.name} — [SIM] sería MOVIDO → ...\\{dst_dir.name}"

    dst_dir.mkdir(parents=True, exist_ok=True)
    same = src.stat().st_dev == dst_dir.stat().st_dev

    if dst.exists():
        try:
            sz = src.stat().st_size
            if sz == dst.stat().st_size:
                return "OMITIDO", f"{src.name} — mismo tamaño en destino"
        except OSError as e:
            return "ERROR", f"{src.name} — {e}"
        tmp = dst_dir / f".axtemp_{uuid.uuid4().hex}_{src.name}"
        try:
            if same:
                shutil.move(str(src), str(tmp)); tmp.replace(dst)
            else:
                shutil.copy2(str(src), str(tmp))
                if not tmp.exists() or tmp.stat().st_size != sz:
                    tmp.unlink(missing_ok=True)
                    return "ERROR", f"{src.name} — copia incompleta, original intacto"
                tmp.replace(dst); src.unlink()
            return "SOBREESCRITO", f"{src.name} — sobreescrito (tamaño diferente)"
        except Exception as e:
            tmp.unlink(missing_ok=True)
            return "ERROR", f"{src.name} — {e}"
    else:
        sz = src.stat().st_size
        tmp = dst_dir / f".axtemp_{uuid.uuid4().hex}_{src.name}"
        try:
            if same:
                shutil.move(str(src), str(tmp)); tmp.replace(dst)
            else:
                shutil.copy2(str(src), str(tmp))
                if not tmp.exists() or tmp.stat().st_size != sz:
                    tmp.unlink(missing_ok=True)
                    return "ERROR", f"{src.name} — copia incompleta, original intacto"
                tmp.replace(dst); src.unlink()
            return "MOVIDO", f"{src.name} → ...\\{dst_dir.name}"
        except Exception as e:
            tmp.unlink(missing_ok=True)
            return "ERROR", f"{src.name} — {e}"

def atomic_move_folder(src: Path, dst_dir: Path, simulate=False):
    if simulate:
        return "SIMULADO", f"{src.name}\\ — [SIM] sería MOVIDO → ...\\{dst_dir.name}"
    dst = dst_dir / src.name
    try:
        dst_dir.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            for item in src.iterdir(): shutil.move(str(item), str(dst/item.name))
            src.rmdir()
        else:
            shutil.move(str(src), str(dst))
        return "MOVIDO", f"{src.name}\\ → ...\\{dst_dir.name}"
    except Exception as e:
        return "ERROR", f"{src.name}\\ — {e}"

def match_rule(name, rules):
    low = name.lower()
    for r in rules:
        if r["keyword"].lower() in low: return r
    return None

def process_files(source, rules, workers, inc_folders, extensions,
                  simulate, prog_cb, log_cb, done_cb, stop_ev):
    sp = Path(source)
    try:
        for f in sp.iterdir():
            if f.name.startswith(".axtemp_"): f.unlink(missing_ok=True)
    except Exception: pass
    try: all_items = list(sp.iterdir())
    except Exception as e:
        log_cb("ERROR", f"No se pudo leer la carpeta: {e}")
        done_cb(0,0,0,1,0,0); return

    ext_l = [e.lower() for e in extensions] if extensions else []
    items = []
    for item in all_items:
        if item.name.startswith(".axtemp_"): continue
        if item.is_file():
            if not ext_l or item.suffix.lower() in ext_l: items.append(item)
        elif item.is_dir() and inc_folders: items.append(item)

    total = len(items)
    log_cb("INFO", f"Escaneando {sp.name} — {total} elementos {'[SIMULACIÓN]' if simulate else ''}")
    log_cb("INFO", f"Workers: {workers} | Extensiones: {', '.join(ext_l) if ext_l else 'todas'}")

    moved=omit=sobre=err=sim_n=processed=0
    start = time.time()

    def run_item(item):
        if stop_ev.is_set(): return None
        rule = match_rule(item.name, rules)
        if not rule: return ("IGNORADO", f"{item.name} — sin coincidencia", False)
        fn = atomic_move_folder if item.is_dir() else atomic_move
        s, m = fn(item, Path(rule["dest"]), simulate)
        return (s, m, True)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(run_item, i): i for i in items}
        for fut in as_completed(futures):
            if stop_ev.is_set(): break
            res = fut.result()
            if res is None: continue
            status, msg, matched = res
            processed += 1
            elapsed = time.time() - start
            if matched:
                if status=="MOVIDO":         moved+=1
                elif status=="OMITIDO":      omit+=1
                elif status=="SOBREESCRITO": sobre+=1
                elif status=="ERROR":        err+=1
                elif status=="SIMULADO":     sim_n+=1
            log_cb(status, msg)
            prog_cb(processed, total, elapsed)

    done_cb(moved, omit, sobre, err, total, time.time()-start, sim_n)


# ── WIDGETS ──────────────────────────────────────────────────────────────────
class PathEntry(ctk.CTkFrame):
    """Read-only scrollable path field with optional browse button."""
    def __init__(self, master, on_browse=None, **kw):
        super().__init__(master, fg_color=COLORS["panel"],
                         border_color=COLORS["border2"], border_width=1,
                         corner_radius=4, height=32, **kw)
        self.pack_propagate(False)
        self._var = tk.StringVar(value="Sin seleccionar...")
        self._entry = tk.Entry(self, textvariable=self._var,
                               font=("Courier New", 10),
                               fg=COLORS["muted2"], bg=COLORS["panel"],
                               relief="flat", bd=0,
                               readonlybackground=COLORS["panel"],
                               insertbackground=COLORS["panel"],
                               state="readonly")
        self._entry.pack(side="left", fill="both", expand=True, padx=8)
        if on_browse:
            ctk.CTkButton(self, text="📁", width=30, height=28,
                          fg_color=COLORS["panel"], hover_color=COLORS["border2"],
                          text_color=COLORS["muted2"], border_width=0,
                          corner_radius=3, font=("Segoe UI", 12),
                          command=on_browse).pack(side="right", padx=2)
    def get(self): return self._var.get()
    def set(self, val, active=False):
        self._var.set(val)
        self._entry.configure(fg=COLORS["accent"] if active else COLORS["muted2"])
        self.configure(border_color=COLORS["accent"] if active else COLORS["border2"])


class LogBox(tk.Text):
    """Log panel with colored tags and both scrollbars."""
    def __init__(self, master, font_size=13, **kw):
        super().__init__(master, bg=COLORS["bg"], fg=COLORS["muted2"],
                         font=("Courier New", font_size),
                         relief="flat", bd=0, state="disabled",
                         wrap="none", **kw)
        self._lines = []
        self._setup_tags()

    def _setup_tags(self):
        cfg = self.tag_configure
        cfg("ts",       foreground=COLORS["muted"])
        cfg("fname",    foreground=COLORS["text"])
        cfg("dest_col", foreground=COLORS["accent2"])
        cfg("arrow",    foreground=COLORS["muted"])
        cfg("msg",      foreground=COLORS["muted2"])
        cfg("MOVIDO",       foreground=COLORS["success"])
        cfg("OMITIDO",      foreground=COLORS["warn"])
        cfg("SOBREESCRITO", foreground=COLORS["sobre"])
        cfg("ERROR",        foreground=COLORS["error"])
        cfg("INFO",         foreground=COLORS["muted2"])
        cfg("IGNORADO",     foreground=COLORS["ignorado"])
        cfg("SIMULADO",     foreground=COLORS["sim"])
        cfg("divider",      foreground=COLORS["border"])

    def set_font_size(self, size):
        self.configure(font=("Courier New", size))

    def append(self, tag, msg):
        self.configure(state="normal")
        ts = datetime.now().strftime("%H:%M:%S")
        pad = f"[{tag}]".ljust(12)
        self.insert("end", f"  {ts}  ", "ts")
        self.insert("end", pad, tag)
        if "→" in msg:
            p = msg.split("→", 1)
            self.insert("end", "  ", "msg")
            self.insert("end", p[0].strip(), "fname")
            self.insert("end", "  →  ", "arrow")
            self.insert("end", p[1].strip(), "dest_col")
        elif " — " in msg:
            p = msg.split(" — ", 1)
            self.insert("end", "  " + p[0], "fname")
            self.insert("end", " — " + p[1], "msg")
        else:
            self.insert("end", "  " + msg, "msg")
        self.insert("end", "\n")
        self.configure(state="disabled")
        self.see("end")
        self._lines.append(f"  {ts}  {pad}  {msg}")

    def clear(self):
        self.configure(state="normal"); self.delete("1.0","end")
        self.configure(state="disabled"); self._lines.clear()

    def divider(self):
        self.configure(state="normal")
        self.insert("end", "  " + "─"*72 + "\n", "divider")
        self.configure(state="disabled")

    def get_lines(self): return list(self._lines)


# ── SORT POPUP ────────────────────────────────────────────────────────────────
class SortPopup(tk.Toplevel):
    def __init__(self, master, on_sort):
        super().__init__(master)
        self.overrideredirect(True)
        self.configure(bg=COLORS["border2"])
        self._on_sort = on_sort
        self._build()
        self.bind("<FocusOut>", lambda e: self.destroy())
        self.after(10, self.focus_set)

    def _row(self, text, order):
        f = tk.Frame(self, bg=COLORS["panel"])
        f.pack(fill="x")
        lbl = tk.Label(f, text=text, bg=COLORS["panel"], fg=COLORS["text"],
                       font=("Courier New", 10), anchor="w", padx=10, pady=7, cursor="hand2")
        lbl.pack(fill="x")
        lbl.bind("<Enter>", lambda e: lbl.configure(bg=COLORS["border"]))
        lbl.bind("<Leave>", lambda e: lbl.configure(bg=COLORS["panel"]))
        lbl.bind("<Button-1>", lambda e: (self._on_sort(order), self.destroy()))
        tk.Frame(f, bg=COLORS["border2"], height=1).pack(fill="x")

    def _build(self):
        self._row("📅  Fecha (reciente primero)", "date")
        self._row("🔤  Nombre destino (A→Z)", "name")

    def show_near(self, widget):
        self.update_idletasks()
        x = widget.winfo_rootx()
        y = widget.winfo_rooty() + widget.winfo_height() + 2
        self.geometry(f"200x60+{x}+{y}")


# ── SETTINGS ─────────────────────────────────────────────────────────────────
class SettingsPanel(ctk.CTkToplevel):
    def __init__(self, master, cfg, on_save):
        super().__init__(master)
        self.title("Ajustes — ArchiveX")
        self.geometry("440x580")
        self.resizable(False, True)
        self.maxsize(440, 750)
        self.configure(fg_color=COLORS["bg"])
        self.grab_set()
        self._cfg = cfg
        self._on_save = on_save
        self._inc_folders = tk.BooleanVar(value=cfg.get("include_folders", False))
        self._simulation  = tk.BooleanVar(value=cfg.get("simulation", False))
        self._save_log    = tk.BooleanVar(value=cfg.get("save_log", False))
        self._log_folder  = tk.StringVar(value=cfg.get("log_folder", ""))
        self._font_size   = tk.StringVar(value=cfg.get("font_size", "Normal"))
        self._extensions  = list(cfg.get("extensions", DEFAULT_EXTENSIONS))
        self._workers_var = tk.IntVar(value=cfg.get("workers", 3))
        self._build()
        self.after(100, self._center)

    def _center(self):
        self.update_idletasks()
        x = self.master.winfo_x() + (self.master.winfo_width()  - 440)//2
        y = self.master.winfo_y() + (self.master.winfo_height() - 580)//2
        self.geometry(f"+{x}+{y}")

    def _build(self):
        fs = FONT_SIZES.get(self._cfg.get("font_size","Normal"), 13)

        # Fixed title
        tb = ctk.CTkFrame(self, height=36, fg_color="#0a0c0e", corner_radius=0)
        tb.pack(fill="x", side="top"); tb.pack_propagate(False)
        ctk.CTkLabel(tb, text="⚙  AJUSTES", font=ctk.CTkFont("Courier New", fs, "bold"),
                     text_color=COLORS["muted2"]).pack(side="left", padx=14)

        # Fixed bottom buttons
        ctk.CTkFrame(self, height=1, fg_color=COLORS["border"], corner_radius=0).pack(fill="x", side="bottom")
        br = ctk.CTkFrame(self, fg_color=COLORS["surface"], height=52, corner_radius=0)
        br.pack(fill="x", side="bottom"); br.pack_propagate(False)
        ctk.CTkButton(br, text="CANCELAR", width=100, height=32,
                      font=ctk.CTkFont("Courier New", fs),
                      fg_color="transparent", hover_color=COLORS["border"],
                      border_color=COLORS["border2"], border_width=1,
                      text_color=COLORS["muted2"], corner_radius=3,
                      command=self.destroy).pack(side="left", padx=14)
        ctk.CTkButton(br, text="✓  GUARDAR AJUSTES", height=32,
                      font=ctk.CTkFont("Courier New", fs, "bold"),
                      fg_color=COLORS["accent2"], hover_color="#0066ee",
                      text_color="#ffffff", corner_radius=4,
                      command=self._save).pack(side="right", padx=14)

        # Scrollable content
        sc = ctk.CTkScrollableFrame(self, fg_color=COLORS["bg"], corner_radius=0,
                                    scrollbar_button_color=COLORS["border2"],
                                    scrollbar_button_hover_color=COLORS["border"])
        sc.pack(fill="both", expand=True)
        self._sc = sc

        def section(text):
            ctk.CTkFrame(sc, height=1, fg_color=COLORS["border"], corner_radius=0).pack(fill="x", pady=(10,0))
            f = ctk.CTkFrame(sc, fg_color=COLORS["surface"], height=28, corner_radius=0)
            f.pack(fill="x"); f.pack_propagate(False)
            ctk.CTkLabel(f, text=text, font=ctk.CTkFont("Courier New", max(8,fs-4), "bold"),
                         text_color=COLORS["muted"]).pack(side="left", padx=14)
            ctk.CTkFrame(sc, height=1, fg_color=COLORS["border"], corner_radius=0).pack(fill="x")

        def cbrow(text, var, sub=None):
            row = ctk.CTkFrame(sc, fg_color="transparent", corner_radius=0)
            row.pack(fill="x", padx=14, pady=(8,0))
            ctk.CTkCheckBox(row, text=text, variable=var,
                            font=ctk.CTkFont("Segoe UI", fs),
                            text_color=COLORS["text"], fg_color=COLORS["accent2"],
                            hover_color=COLORS["accent"], border_color=COLORS["border2"],
                            checkmark_color=COLORS["bg"], corner_radius=3).pack(side="left")
            if sub:
                ctk.CTkLabel(row, text=sub, font=ctk.CTkFont("Segoe UI", max(9,fs-3)),
                             text_color=COLORS["muted"]).pack(side="left", padx=(8,0))

        # 1 — ARCHIVOS Y CARPETAS
        section("ARCHIVOS Y CARPETAS")
        cbrow("Incluir carpetas", self._inc_folders, "— mueve también carpetas completas")

        ef = ctk.CTkFrame(sc, fg_color="transparent", corner_radius=0)
        ef.pack(fill="x", padx=14, pady=(12,0))
        ctk.CTkLabel(ef, text="EXTENSIONES A PROCESAR",
                     font=ctk.CTkFont("Courier New", max(8,fs-4), "bold"),
                     text_color=COLORS["muted"]).pack(anchor="w")
        ctk.CTkLabel(ef, text="Escribe la extensión y presiona +. Vacío = cualquier tipo.",
                     font=ctk.CTkFont("Segoe UI", max(9,fs-3)),
                     text_color=COLORS["muted"]).pack(anchor="w", pady=(2,6))
        ar = ctk.CTkFrame(ef, fg_color="transparent", corner_radius=0)
        ar.pack(fill="x")
        self._ext_var = tk.StringVar()
        ctk.CTkEntry(ar, textvariable=self._ext_var, placeholder_text=".mp4",
                     font=ctk.CTkFont("Courier New", fs),
                     fg_color=COLORS["panel"], border_color=COLORS["border2"],
                     text_color=COLORS["text"], placeholder_text_color=COLORS["muted"],
                     corner_radius=4, height=30, width=120).pack(side="left")
        ctk.CTkButton(ar, text="+", width=30, height=30,
                      font=ctk.CTkFont("Courier New", fs, "bold"),
                      fg_color=COLORS["panel"], hover_color=COLORS["border"],
                      border_color=COLORS["border2"], border_width=1,
                      text_color=COLORS["accent"], corner_radius=3,
                      command=self._add_ext).pack(side="left", padx=(6,0))
        self._ext_list = ctk.CTkFrame(ef, fg_color="transparent", corner_radius=0)
        self._ext_list.pack(fill="x", pady=(6,0))
        self._refresh_ext(fs)

        # 2 — EJECUCIÓN
        section("EJECUCIÓN")
        wf = ctk.CTkFrame(sc, fg_color="transparent", corner_radius=0)
        wf.pack(fill="x", padx=14, pady=(10,0))
        ctk.CTkLabel(wf, text="ARCHIVOS SIMULTÁNEOS",
                     font=ctk.CTkFont("Courier New", max(8,fs-4), "bold"),
                     text_color=COLORS["muted"]).pack(anchor="w", pady=(0,4))
        wr = ctk.CTkFrame(wf, fg_color="transparent", corner_radius=0)
        wr.pack(fill="x")
        self._workers_lbl = ctk.CTkLabel(wr, text=str(self._workers_var.get()),
                                         font=ctk.CTkFont("Courier New", fs+2, "bold"),
                                         text_color=COLORS["accent"], width=24)
        self._workers_lbl.pack(side="right")
        ctk.CTkSlider(wr, from_=1, to=8, number_of_steps=7,
                      variable=self._workers_var,
                      button_color=COLORS["accent"], button_hover_color=COLORS["accent2"],
                      progress_color=COLORS["accent2"], fg_color=COLORS["border2"],
                      command=lambda v: self._workers_lbl.configure(text=str(int(float(v))))).pack(
            side="left", fill="x", expand=True, padx=(0,8))

        cbrow("Modo simulación", self._simulation, "— muestra qué haría sin mover nada")

        # 3 — APARIENCIA
        section("APARIENCIA")
        af = ctk.CTkFrame(sc, fg_color="transparent", corner_radius=0)
        af.pack(fill="x", padx=14, pady=(10,0))
        ctk.CTkLabel(af, text="TAMAÑO DE FUENTE",
                     font=ctk.CTkFont("Courier New", max(8,fs-4), "bold"),
                     text_color=COLORS["muted"]).pack(side="left", padx=(0,14))
        for lbl in ["Pequeño","Normal","Grande"]:
            ctk.CTkRadioButton(af, text=lbl, variable=self._font_size, value=lbl,
                               font=ctk.CTkFont("Segoe UI", fs),
                               text_color=COLORS["text"], fg_color=COLORS["accent2"],
                               hover_color=COLORS["accent"],
                               border_color=COLORS["border2"]).pack(side="left", padx=(0,10))

        # 4 — REGISTRO
        section("REGISTRO (LOG)")
        cbrow("Guardar log en archivo .txt", self._save_log)
        lf = ctk.CTkFrame(sc, fg_color="transparent", corner_radius=0)
        lf.pack(fill="x", padx=14, pady=(8,4))
        ctk.CTkLabel(lf, text="CARPETA PARA GUARDAR LOGS",
                     font=ctk.CTkFont("Courier New", max(8,fs-3)),
                     text_color=COLORS["muted"]).pack(anchor="w", pady=(0,4))
        self._log_entry = PathEntry(lf, on_browse=self._browse_log)
        if self._log_folder.get():
            self._log_entry.set(self._log_folder.get(), active=True)
        self._log_entry.pack(fill="x")

    def _refresh_ext(self, fs=13):
        for w in self._ext_list.winfo_children(): w.destroy()
        for ext in self._extensions:
            chip = ctk.CTkFrame(self._ext_list, fg_color=COLORS["panel"], corner_radius=3, height=26)
            chip.pack(side="left", padx=(0,4), pady=2); chip.pack_propagate(False)
            ctk.CTkLabel(chip, text=ext, font=ctk.CTkFont("Courier New", fs),
                         text_color=COLORS["accent"]).pack(side="left", padx=(8,4))
            ctk.CTkButton(chip, text="✕", width=18, height=18,
                          font=ctk.CTkFont("Courier New", max(8,fs-2)),
                          fg_color="transparent", hover_color=COLORS["border2"],
                          text_color=COLORS["muted"], corner_radius=2,
                          command=lambda e=ext: self._remove_ext(e)).pack(side="right", padx=2)

    def _add_ext(self):
        v = self._ext_var.get().strip().lower()
        if not v: return
        if not v.startswith("."): v = "." + v
        if v not in self._extensions:
            self._extensions.append(v)
            fs = FONT_SIZES.get(self._cfg.get("font_size","Normal"),13)
            self._refresh_ext(fs)
        self._ext_var.set("")

    def _remove_ext(self, ext):
        if ext in self._extensions:
            self._extensions.remove(ext)
            fs = FONT_SIZES.get(self._cfg.get("font_size","Normal"),13)
            self._refresh_ext(fs)

    def _browse_log(self):
        p = filedialog.askdirectory(title="Carpeta para guardar logs")
        if p:
            self._log_folder.set(p)
            self._log_entry.set(p, active=True)

    def _save(self):
        self._cfg["include_folders"] = self._inc_folders.get()
        self._cfg["simulation"]      = self._simulation.get()
        self._cfg["save_log"]        = self._save_log.get()
        self._cfg["log_folder"]      = self._log_folder.get()
        self._cfg["extensions"]      = self._extensions
        self._cfg["font_size"]       = self._font_size.get()
        self._cfg["workers"]         = int(self._workers_var.get())
        save_config(self._cfg)
        self._on_save()
        self.destroy()


# ── MAIN APP ─────────────────────────────────────────────────────────────────
class ArchiveX(ctk.CTk):
    """
    Override iconbitmap at the instance level during CTk.__init__ so CustomTkinter
    can never set its own icon. After init completes, we restore and apply ours.
    """

    def __init__(self):
        # Block iconbitmap calls during CTk's __init__ by shadowing the method
        self._block_iconbitmap = True
        super().__init__()
        self._block_iconbitmap = False

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        self.title("ARCHIVEX - by Jeyren.MPG v1.0")
        self.minsize(820, 560)
        self.configure(fg_color=COLORS["bg"])

        self._cfg        = load_config()
        self._rules      = self._cfg.get("rules", [])
        self._running    = False
        self._stop_ev    = threading.Event()
        self._add_open   = False
        self._srch_open  = False

        global _fs
        _fs = FONT_SIZES.get(self._cfg.get("font_size","Normal"), 13)

        self._build_ui()
        self._load_state()

        # Set icon immediately (CTk init is done, block is off)
        self._set_icon()
        # Open maximized
        self.after(50, lambda: self.state("zoomed"))

    def iconbitmap(self, *args, **kwargs):
        """Block CTk from setting its icon during __init__."""
        if getattr(self, "_block_iconbitmap", False):
            return  # silently ignore CTk's call
        # Normal behavior for our own calls
        super().iconbitmap(*args, **kwargs)

    def wm_iconbitmap(self, *args, **kwargs):
        """Block CTk from setting its icon during __init__."""
        if getattr(self, "_block_iconbitmap", False):
            return
        super().wm_iconbitmap(*args, **kwargs)

    def _set_icon(self):
        """Apply our icon. Called after CTk init is complete (block is off)."""
        try:
            base = Path(sys._MEIPASS) if getattr(sys,"frozen",False) else Path(__file__).parent
            ico = base / "archivex.ico"
            if not ico.exists(): return

            ico_str = str(ico)

            # 1) PIL PhotoImage — most reliable for title bar on Windows 10/11
            if _PIL_OK:
                try:
                    img = Image.open(ico_str).resize((32, 32), Image.LANCZOS)
                    self._icon_photo = ImageTk.PhotoImage(img)
                    self.wm_iconphoto(True, self._icon_photo)
                except Exception: pass

            # 2) iconbitmap — also sets title bar icon
            try:
                self.iconbitmap(ico_str)
            except Exception: pass

        except Exception: pass

    # ── TITLEBAR ─────────────────────────────────────────────────────────────
    def _build_ui(self):
        tb = ctk.CTkFrame(self, height=36, fg_color="#0a0c0e", corner_radius=0)
        tb.pack(fill="x"); tb.pack_propagate(False)
        ctk.CTkLabel(tb, text="ARCHIVE", font=mono(12,True), text_color=COLORS["muted"]).pack(side="left", padx=(14,0))
        ctk.CTkLabel(tb, text="X",       font=mono(12,True), text_color=COLORS["accent"]).pack(side="left")
        ctk.CTkLabel(tb, text="  by Jeyren.MPG  ·  v1.0", font=mono(9), text_color=COLORS["muted"]).pack(side="right", padx=14)
        ctk.CTkButton(tb, text="⚙", width=28, height=24, font=sans(13),
                      fg_color="transparent", hover_color=COLORS["border"],
                      text_color=COLORS["muted2"], corner_radius=3,
                      command=lambda: SettingsPanel(self, self._cfg, self._on_settings_saved)
                      ).pack(side="right", padx=(0,6))

        body = ctk.CTkFrame(self, fg_color=COLORS["bg"], corner_radius=0)
        body.pack(fill="both", expand=True)

        # PanedWindow allows dragging the divider between left and right panels
        self._paned = tk.PanedWindow(body, orient="horizontal",
                                     bg=COLORS["border2"],
                                     sashwidth=5,
                                     sashrelief="flat",
                                     sashpad=0,
                                     handlesize=0,
                                     showhandle=False,
                                     borderwidth=0,
                                     relief="flat")
        self._paned.pack(fill="both", expand=True)

        self._left = ctk.CTkFrame(self._paned, width=270, fg_color=COLORS["surface"],
                                  corner_radius=0)
        self._left.pack_propagate(False)
        self._paned.add(self._left, minsize=200, stretch="never")

        self._right = ctk.CTkFrame(self._paned, fg_color=COLORS["bg"], corner_radius=0)
        self._paned.add(self._right, minsize=400, stretch="always")

        self._build_left()
        self._build_right()
        # Set initial sash position after window draws
        self.after(100, lambda: self._paned.sash_place(0, 270, 0))

    # ── LEFT PANEL ───────────────────────────────────────────────────────────
    def _build_left(self):
        p = self._left

        # Origin — taller since workers removed
        of = ctk.CTkFrame(p, fg_color=COLORS["surface"], corner_radius=0)
        of.pack(fill="x")
        ctk.CTkLabel(of, text="CARPETA ORIGEN", font=mono(max(8,_fs-4), True),
                     text_color=COLORS["muted"]).pack(anchor="w", padx=14, pady=(14,4))
        ow = ctk.CTkFrame(of, fg_color="transparent", corner_radius=0)
        ow.pack(fill="x", padx=14, pady=(0,14))
        self._origin_entry = PathEntry(ow, on_browse=self._browse_origin)
        self._origin_entry.pack(fill="x")

        ctk.CTkFrame(p, height=1, fg_color=COLORS["border"], corner_radius=0).pack(fill="x")

        # Rules header
        rh = ctk.CTkFrame(p, fg_color=COLORS["surface"], height=38, corner_radius=0)
        rh.pack(fill="x"); rh.pack_propagate(False)

        rl = ctk.CTkFrame(rh, fg_color="transparent", corner_radius=0)
        rl.pack(side="left", padx=12)
        ctk.CTkLabel(rl, text="REGLAS — ", font=mono(max(8,_fs-4),True),
                     text_color=COLORS["muted"]).pack(side="left")
        self._rules_count_var = tk.StringVar(value="0")
        ctk.CTkLabel(rl, textvariable=self._rules_count_var, font=mono(max(8,_fs-4),True),
                     text_color=COLORS["accent"]).pack(side="left")

        # Buttons right-to-left: AGREGAR, sort, search
        ctk.CTkButton(rh, text="+ AGREGAR", width=84, height=26,
                      font=mono(_fs, False),
                      fg_color=COLORS["panel"], hover_color=COLORS["border"],
                      border_color=COLORS["border2"], border_width=1,
                      text_color=COLORS["accent"], corner_radius=3,
                      command=self._toggle_add).pack(side="right", padx=(3,10))

        self._sort_btn = ctk.CTkButton(rh, text="⇅", width=28, height=26,
                      font=mono(_fs), fg_color=COLORS["panel"],
                      hover_color=COLORS["border"],
                      border_color=COLORS["border2"], border_width=1,
                      text_color=COLORS["muted2"], corner_radius=3,
                      command=self._show_sort)
        self._sort_btn.pack(side="right", padx=(0,3))

        self._srch_btn = ctk.CTkButton(rh, text="🔍", width=28, height=26,
                      font=sans(_fs), fg_color=COLORS["panel"],
                      hover_color=COLORS["border"],
                      border_color=COLORS["border2"], border_width=1,
                      text_color=COLORS["muted2"], corner_radius=3,
                      command=self._toggle_search)
        self._srch_btn.pack(side="right", padx=(0,3))

        ctk.CTkFrame(p, height=1, fg_color=COLORS["border"], corner_radius=0).pack(fill="x")

        # Rules area — uses grid so search bar can appear/disappear above list
        self._rules_area = ctk.CTkFrame(p, fg_color=COLORS["surface"], corner_radius=0)
        self._rules_area.pack(fill="both", expand=True)
        self._rules_area.grid_rowconfigure(0, weight=0)   # search bar row (fixed height)
        self._rules_area.grid_rowconfigure(1, weight=1)   # rules list row (expands)
        self._rules_area.grid_columnconfigure(0, weight=1)

        # Search bar — row 0, hidden by default (not placed in grid until toggled)
        self._srch_frame = ctk.CTkFrame(self._rules_area, fg_color=COLORS["panel"],
                                        corner_radius=0, height=38)
        self._srch_frame.grid_propagate(False)
        si = ctk.CTkFrame(self._srch_frame, fg_color="transparent", corner_radius=0)
        si.pack(fill="both", expand=True, padx=8, pady=5)
        self._srch_var = tk.StringVar()
        self._srch_var.trace_add("write", lambda *_: self._refresh_rules())
        self._srch_entry = ctk.CTkEntry(si, textvariable=self._srch_var,
                                        placeholder_text="Buscar regla...",
                                        font=mono(13), fg_color=COLORS["surface"],
                                        border_color=COLORS["border2"],
                                        text_color=COLORS["text"],
                                        placeholder_text_color=COLORS["muted"],
                                        corner_radius=3, height=26, border_width=1)
        self._srch_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(si, text="✕", width=24, height=24, font=mono(13),
                      fg_color="transparent", hover_color=COLORS["border2"],
                      text_color=COLORS["muted"], corner_radius=3,
                      command=self._close_search).pack(side="right", padx=(4,0))

        # Rules scrollable list — row 0 when search hidden, row 1 when visible
        self._rules_list = ctk.CTkScrollableFrame(
            self._rules_area, fg_color=COLORS["surface"], corner_radius=0,
            scrollbar_button_color=COLORS["border2"],
            scrollbar_button_hover_color=COLORS["border"])
        self._rules_list.grid(row=0, column=0, sticky="nsew", rowspan=2)

        # Add rule form — packed at bottom of _left when open
        self._add_form = ctk.CTkFrame(p, fg_color=COLORS["panel"], corner_radius=0,
                                      border_width=1, border_color=COLORS["border2"])
        self._kw_var = tk.StringVar()
        self._new_dest = None
        ctk.CTkLabel(self._add_form, text="PALABRA CLAVE", font=mono(max(8,_fs-3)),
                     text_color=COLORS["muted"]).pack(anchor="w", padx=12, pady=(10,2))
        ctk.CTkEntry(self._add_form, textvariable=self._kw_var,
                     placeholder_text="ej: detalles con danilo",
                     font=mono(_fs), fg_color=COLORS["surface"],
                     border_color=COLORS["border2"], text_color=COLORS["text"],
                     placeholder_text_color=COLORS["muted"],
                     corner_radius=4, height=30).pack(fill="x", padx=12)
        ctk.CTkLabel(self._add_form, text="CARPETA DESTINO", font=mono(max(8,_fs-3)),
                     text_color=COLORS["muted"]).pack(anchor="w", padx=12, pady=(8,2))
        self._dest_entry = PathEntry(self._add_form, on_browse=self._browse_dest)
        self._dest_entry.pack(fill="x", padx=12)
        ar = ctk.CTkFrame(self._add_form, fg_color="transparent", corner_radius=0)
        ar.pack(fill="x", padx=12, pady=(8,10))
        ctk.CTkButton(ar, text="CANCELAR", width=84, height=28, font=mono(_fs),
                      fg_color="transparent", hover_color=COLORS["border"],
                      border_color=COLORS["border2"], border_width=1,
                      text_color=COLORS["muted2"], corner_radius=3,
                      command=self._toggle_add).pack(side="left")
        ctk.CTkButton(ar, text="+ GUARDAR REGLA", height=28, font=mono(_fs),
                      fg_color=COLORS["panel"], hover_color=COLORS["border"],
                      border_color=COLORS["border2"], border_width=1,
                      text_color=COLORS["accent"], corner_radius=3,
                      command=self._save_rule).pack(side="right", fill="x", expand=True, padx=(8,0))

    # ── RIGHT PANEL ──────────────────────────────────────────────────────────
    def _build_right(self):
        p = self._right

        # Stats bar
        sb = ctk.CTkFrame(p, height=48, fg_color=COLORS["surface"], corner_radius=0)
        sb.pack(fill="x"); sb.pack_propagate(False)
        self._stat_vars = {}
        for i,(key,lbl,color) in enumerate([
            ("moved","Movidos",COLORS["success"]),("omit","Omitidos",COLORS["warn"]),
            ("sobre","Sobreescritos",COLORS["sobre"]),("err","Errores",COLORS["error"])]):
            col = ctk.CTkFrame(sb, fg_color="transparent", corner_radius=0)
            col.pack(side="left", fill="both", expand=True)
            if i<3: ctk.CTkFrame(col,width=1,fg_color=COLORS["border"],corner_radius=0).pack(side="right",fill="y")
            inn = ctk.CTkFrame(col, fg_color="transparent", corner_radius=0); inn.pack(expand=True)
            ctk.CTkFrame(inn,width=7,height=7,fg_color=color,corner_radius=4).pack(side="left",padx=(0,6))
            ctk.CTkLabel(inn,text=lbl,font=sans(10),text_color=COLORS["muted2"]).pack(side="left")
            v = tk.StringVar(value="0"); self._stat_vars[key]=v
            ctk.CTkLabel(inn,textvariable=v,font=mono(15,True),text_color=COLORS["text"],width=30).pack(side="left",padx=(8,0))

        ctk.CTkFrame(p, height=1, fg_color=COLORS["border"], corner_radius=0).pack(fill="x")

        # Log area with custom-drawn scrollbars
        lc = ctk.CTkFrame(p, fg_color=COLORS["bg"], corner_radius=0)
        lc.pack(fill="both", expand=True)

        fs_log = FONT_SIZES.get(self._cfg.get("font_size","Normal"), 13)
        self._log = LogBox(lc, font_size=fs_log)

        # Custom vertical scrollbar (Canvas-based)
        self._vsb_canvas = tk.Canvas(lc, width=10, bg=COLORS["panel"],
                                     highlightthickness=0, bd=0)
        self._vsb_canvas.pack(side="right", fill="y", padx=(0,2), pady=2)
        self._vsb_thumb = self._vsb_canvas.create_rectangle(
            2, 0, 8, 40, fill=COLORS["accent2"], outline="", tags="vthumb")

        # Custom horizontal scrollbar (Canvas-based)
        self._hsb_canvas = tk.Canvas(lc, height=10, bg=COLORS["panel"],
                                     highlightthickness=0, bd=0)
        self._hsb_canvas.pack(side="bottom", fill="x", padx=2, pady=(0,2))
        self._hsb_thumb = self._hsb_canvas.create_rectangle(
            0, 2, 40, 8, fill=COLORS["accent2"], outline="", tags="hthumb")

        self._log.pack(fill="both", expand=True)
        self._log.configure(
            yscrollcommand=lambda *a: self._update_vsb(*a),
            xscrollcommand=lambda *a: self._update_hsb(*a))

        # Bind scroll interactions
        self._vsb_canvas.bind("<Button-1>",  self._vsb_click)
        self._vsb_canvas.bind("<B1-Motion>", self._vsb_drag)
        self._vsb_canvas.bind("<Enter>",
            lambda e: self._vsb_canvas.itemconfig("vthumb", fill=COLORS["accent"]))
        self._vsb_canvas.bind("<Leave>",
            lambda e: self._vsb_canvas.itemconfig("vthumb", fill=COLORS["accent2"]))
        self._hsb_canvas.bind("<Button-1>",  self._hsb_click)
        self._hsb_canvas.bind("<B1-Motion>", self._hsb_drag)
        self._hsb_canvas.bind("<Enter>",
            lambda e: self._hsb_canvas.itemconfig("hthumb", fill=COLORS["accent"]))
        self._hsb_canvas.bind("<Leave>",
            lambda e: self._hsb_canvas.itemconfig("hthumb", fill=COLORS["accent2"]))
        self._log.bind("<MouseWheel>", self._on_mousewheel)
        self._vsb_pos = (0.0, 1.0)
        self._hsb_pos = (0.0, 1.0)
        self._vsb_drag_start = None
        self._hsb_drag_start = None

        # Idle placeholder
        self._idle = ctk.CTkFrame(lc, fg_color=COLORS["bg"], corner_radius=0)
        self._idle.place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(self._idle, text="◉  LISTO", font=mono(11,True),
                     text_color=COLORS["border2"]).pack()
        ctk.CTkLabel(self._idle, text="Configura la carpeta origen y ejecuta",
                     font=sans(10), text_color=COLORS["muted"]).pack()

        ctk.CTkFrame(p, height=1, fg_color=COLORS["border"], corner_radius=0).pack(fill="x")

        # Bottom bar — ALWAYS VISIBLE (packed last with side=bottom before log)
        bot = ctk.CTkFrame(p, height=56, fg_color=COLORS["surface"], corner_radius=0)
        bot.pack(fill="x", side="bottom"); bot.pack_propagate(False)
        pw = ctk.CTkFrame(bot, fg_color="transparent", corner_radius=0)
        pw.pack(side="left", fill="both", expand=True, padx=20, pady=8)
        tr = ctk.CTkFrame(pw, fg_color="transparent", corner_radius=0); tr.pack(fill="x")
        self._prog_lbl  = ctk.CTkLabel(tr, text="Esperando...", font=mono(9), text_color=COLORS["muted2"])
        self._prog_lbl.pack(side="left")
        self._prog_time = ctk.CTkLabel(tr, text="0.00s",        font=mono(9), text_color=COLORS["muted2"])
        self._prog_time.pack(side="right")
        self._progbar = ctk.CTkProgressBar(pw, height=3, progress_color=COLORS["accent"],
                                           fg_color=COLORS["border2"], corner_radius=2)
        self._progbar.set(0); self._progbar.pack(fill="x", pady=(4,0))
        self._run_btn = ctk.CTkButton(bot, text="▶  EJECUTAR", width=140, height=36,
                                      font=mono(11,True), fg_color=COLORS["accent2"],
                                      hover_color="#0066ee", text_color="#ffffff",
                                      corner_radius=5, command=self._toggle_run)
        self._run_btn.pack(side="right", padx=20)

    # ── STATE ─────────────────────────────────────────────────────────────────
    def _load_state(self):
        src = self._cfg.get("source","")
        if src: self._origin_entry.set(src, active=True)
        self._refresh_rules()
        self._update_run_btn()

    def _update_run_btn(self):
        if self._cfg.get("simulation",False):
            self._run_btn.configure(text="▷  SIMULAR", fg_color=COLORS["sim"], hover_color="#cc7700")
        else:
            self._run_btn.configure(text="▶  EJECUTAR", fg_color=COLORS["accent2"], hover_color="#0066ee")

    def _refresh_rules(self):
        for w in self._rules_list.winfo_children(): w.destroy()
        self._rules_count_var.set(str(len(self._rules)))

        rules = list(self._rules)
        if self._cfg.get("sort_order","date") == "name":
            rules = sorted(rules, key=lambda r: Path(r.get("dest","")).name.lower())

        q = self._srch_var.get().strip().lower() if hasattr(self,"_srch_var") else ""
        if q:
            rules = [r for r in rules if q in r.get("keyword","").lower()
                     or q in Path(r.get("dest","")).name.lower()]

        if not rules:
            msg = "Sin coincidencias" if q else "Sin reglas. Pulsa + AGREGAR"
            ctk.CTkLabel(self._rules_list, text=msg, font=mono(_fs),
                         text_color=COLORS["muted"]).pack(pady=20)
            return

        for rule in rules:
            orig = next((i for i,r in enumerate(self._rules) if r is rule), -1)
            self._rule_row(orig, rule, q)

    def _rule_row(self, idx, rule, hl=""):
        row = ctk.CTkFrame(self._rules_list, fg_color="transparent", height=42, corner_radius=0)
        row.pack(fill="x"); row.pack_propagate(False)
        bar = ctk.CTkFrame(row, width=2, fg_color="transparent", corner_radius=0)
        bar.pack(side="left", fill="y")
        ctk.CTkFrame(row, width=6, height=6, fg_color=COLORS["accent"], corner_radius=3).pack(side="left", padx=(8,0))

        # Delete button FIRST (side=right) so it always has priority over text
        del_btn = ctk.CTkButton(row, text="✕", width=28, height=28, font=mono(13),
                      fg_color="transparent", hover_color=COLORS["border"],
                      text_color=COLORS["muted"], corner_radius=3,
                      command=lambda i=idx: self._del_rule(i))
        del_btn.pack(side="right", padx=(0,6))

        # Text info fills remaining space — anchor="w", no wrapping
        inf = ctk.CTkFrame(row, fg_color="transparent", corner_radius=0)
        inf.pack(side="left", fill="both", expand=True, padx=(8,0))
        ds = Path(rule.get("dest","")).name or rule.get("dest","")
        kw = rule.get("keyword","")
        kc = COLORS["accent"] if (hl and hl in kw.lower()) else COLORS["text"]
        dc = COLORS["accent"] if (hl and hl in ds.lower()) else COLORS["muted2"]
        ctk.CTkLabel(inf, text=kw, font=mono(13),
                     text_color=kc, anchor="w", wraplength=0).pack(fill="x")
        ctk.CTkLabel(inf, text=f"→ {ds}", font=mono(11),
                     text_color=dc, anchor="w", wraplength=0).pack(fill="x")

        def on_e(e): row.configure(fg_color=COLORS["panel"]); bar.configure(fg_color=COLORS["accent2"])
        def on_l(e): row.configure(fg_color="transparent");   bar.configure(fg_color="transparent")
        for w in [row]+list(row.winfo_children()):
            w.bind("<Enter>", on_e); w.bind("<Leave>", on_l)

    # ── ACTIONS ───────────────────────────────────────────────────────────────
    # ── CUSTOM SCROLLBARS ────────────────────────────────────────────────────
    def _update_vsb(self, first, last):
        first, last = float(first), float(last)
        self._vsb_pos = (first, last)
        h = self._vsb_canvas.winfo_height()
        if h < 2: return
        y0 = int(first * h) + 2
        y1 = max(y0 + 12, int(last * h) - 2)
        self._vsb_canvas.coords("vthumb", 2, y0, 8, y1)

    def _update_hsb(self, first, last):
        first, last = float(first), float(last)
        self._hsb_pos = (first, last)
        w = self._hsb_canvas.winfo_width()
        if w < 2: return
        x0 = int(first * w) + 2
        x1 = max(x0 + 12, int(last * w) - 2)
        self._hsb_canvas.coords("hthumb", x0, 2, x1, 8)

    def _vsb_click(self, e):
        h = self._vsb_canvas.winfo_height()
        if h < 2: return
        frac = e.y / h
        span = self._vsb_pos[1] - self._vsb_pos[0]
        self._log.yview_moveto(max(0.0, frac - span/2))
        self._vsb_drag_start = (e.y, self._vsb_pos[0])

    def _vsb_drag(self, e):
        if self._vsb_drag_start is None: return
        h = self._vsb_canvas.winfo_height()
        if h < 2: return
        dy = (e.y - self._vsb_drag_start[0]) / h
        self._log.yview_moveto(max(0.0, self._vsb_drag_start[1] + dy))

    def _hsb_click(self, e):
        w = self._hsb_canvas.winfo_width()
        if w < 2: return
        frac = e.x / w
        span = self._hsb_pos[1] - self._hsb_pos[0]
        self._log.xview_moveto(max(0.0, frac - span/2))
        self._hsb_drag_start = (e.x, self._hsb_pos[0])

    def _hsb_drag(self, e):
        if self._hsb_drag_start is None: return
        w = self._hsb_canvas.winfo_width()
        if w < 2: return
        dx = (e.x - self._hsb_drag_start[0]) / w
        self._log.xview_moveto(max(0.0, self._hsb_drag_start[1] + dx))

    def _on_mousewheel(self, e):
        self._log.yview_scroll(int(-1*(e.delta/120)), "units")

    def _on_settings_saved(self):
        global _fs
        _fs = FONT_SIZES.get(self._cfg.get("font_size","Normal"), 13)
        self._log.set_font_size(_fs)
        self._update_run_btn()

    def _browse_origin(self):
        p = filedialog.askdirectory(title="Seleccionar carpeta origen")
        if p:
            self._origin_entry.set(p, active=True)
            self._cfg["source"] = p; save_config(self._cfg)

    def _toggle_add(self):
        self._add_open = not self._add_open
        if self._add_open:
            self._add_form.pack(fill="x", side="bottom")
            self._kw_var.set("")
            self._dest_entry.set("Sin seleccionar...")
            self._new_dest = None
        else:
            self._add_form.pack_forget()

    def _browse_dest(self):
        p = filedialog.askdirectory(title="Seleccionar carpeta destino")
        if p:
            self._new_dest = p
            self._dest_entry.set(p, active=True)

    def _save_rule(self):
        kw = self._kw_var.get().strip()
        if not kw or not self._new_dest: return
        self._rules.insert(0, {"keyword":kw.lower(),"dest":self._new_dest,
                                "created_at":datetime.now().isoformat()})
        self._cfg["rules"] = self._rules; save_config(self._cfg)
        self._refresh_rules(); self._toggle_add()

    def _del_rule(self, idx):
        if 0<=idx<len(self._rules):
            self._rules.pop(idx)
            self._cfg["rules"] = self._rules; save_config(self._cfg)
            self._refresh_rules()

    def _toggle_search(self):
        self._srch_open = not self._srch_open
        if self._srch_open:
            # Place search at row 0, push list to row 1
            self._srch_frame.grid(row=0, column=0, sticky="ew")
            self._rules_list.grid(row=1, column=0, sticky="nsew", rowspan=1)
            self._rules_area.grid_rowconfigure(0, weight=0)
            self._rules_area.grid_rowconfigure(1, weight=1)
            self._srch_btn.configure(border_color=COLORS["accent"], text_color=COLORS["accent"])
            self._srch_entry.focus_set()
        else:
            self._close_search()

    def _close_search(self):
        self._srch_open = False
        self._srch_frame.grid_remove()
        self._rules_list.grid(row=0, column=0, sticky="nsew", rowspan=2)
        self._srch_var.set("")
        self._srch_btn.configure(border_color=COLORS["border2"], text_color=COLORS["muted2"])

    def _show_sort(self):
        p = SortPopup(self, on_sort=self._apply_sort)
        p.show_near(self._sort_btn)

    def _apply_sort(self, order):
        self._cfg["sort_order"] = order; save_config(self._cfg)
        self._refresh_rules()

    # ── RUN ───────────────────────────────────────────────────────────────────
    def _toggle_run(self):
        if self._running:
            self._stop_ev.set(); self._running = False; self._update_run_btn()
        else: self._start_run()

    def _start_run(self):
        src = self._origin_entry.get()
        if src in ("Sin seleccionar...",""):
            self._log_add("ERROR","Selecciona una carpeta origen primero."); return
        if not os.path.isdir(src):
            self._log_add("ERROR",f"La carpeta no existe: {src}"); return
        if not self._rules:
            self._log_add("ERROR","No hay reglas definidas."); return

        self._log.clear(); self._idle.place_forget()
        for k in self._stat_vars: self._stat_vars[k].set("0")
        self._progbar.set(0)
        self._prog_lbl.configure(text="0 / ? archivos")
        self._prog_time.configure(text="0.00s")
        self._running = True; self._stop_ev.clear()
        self._run_btn.configure(text="■  DETENER", fg_color=COLORS["run_stop"], hover_color="#aa1a00")

        threading.Thread(
            target=process_files,
            args=(src, self._rules[:], int(self._cfg.get("workers",3)),
                  self._cfg.get("include_folders",False),
                  self._cfg.get("extensions",DEFAULT_EXTENSIONS),
                  self._cfg.get("simulation",False),
                  self._prog_cb, self._log_cb, self._done_cb, self._stop_ev),
            daemon=True).start()

    def _prog_cb(self, cur, tot, elapsed):
        self.after(0, lambda: (
            self._progbar.set(cur/tot if tot else 0),
            self._prog_lbl.configure(text=f"{cur} / {tot} archivos"),
            self._prog_time.configure(text=f"{elapsed:.2f}s")
        ))

    def _log_cb(self, tag, msg):
        self.after(0, lambda t=tag, m=msg: self._log_add(t, m))

    def _log_add(self, tag, msg):
        self._log.append(tag, msg)

    def _done_cb(self, moved, omit, sobre, err, total, elapsed, sim_n=0):
        self.after(0, lambda: self._finish(moved,omit,sobre,err,total,elapsed,sim_n))

    def _finish(self, moved, omit, sobre, err, total, elapsed, sim_n):
        self._running = False; self._update_run_btn()
        sim = self._cfg.get("simulation",False)
        if not sim:
            self._stat_vars["moved"].set(str(moved))
            self._stat_vars["omit"].set(str(omit))
            self._stat_vars["sobre"].set(str(sobre))
            self._stat_vars["err"].set(str(err))
        matched = moved+omit+sobre+err+sim_n
        ignored = total-matched
        self._log.divider()
        pre = "[SIMULACIÓN] " if sim else ""
        self._log_add("INFO", f"{pre}Completado — {elapsed:.2f}s — {matched}/{total} ({ignored} ignorados)")
        self._progbar.set(1)
        if self._cfg.get("save_log") and self._cfg.get("log_folder"):
            lf = Path(self._cfg["log_folder"])
            if lf.is_dir():
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                lp = lf / f"archivex_log_{ts}.txt"
                try:
                    lp.write_text("\n".join(self._log.get_lines()), encoding="utf-8")
                    self._log_add("INFO", f"Log guardado → {lp.name}")
                except Exception as e:
                    self._log_add("ERROR", f"No se pudo guardar log: {e}")


if __name__ == "__main__":
    # ── DPI AWARENESS — must be set before any window is created ──────────────
    # Without this, Windows scales the app on high-DPI screens making it blurry.
    try:
        import ctypes
        # Per-monitor DPI awareness v2 (Windows 10 1703+)
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            # Fallback: system DPI awareness (Windows Vista+)
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    # Set AppUserModelID BEFORE creating any window
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "Jeyren.ArchiveX.1.0")
    except Exception:
        pass

    app = ArchiveX()
    app.mainloop()
