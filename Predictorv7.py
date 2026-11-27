#!/usr/bin/env python3
"""
L4D2 Versus ZM special infected spawn predictor by ∇
Donut Steel, or do, idc.

Largely AI slop vibecoded using Claude, don't hate me, or do, idm.

"""

import os
import random
import tkinter as tk

# Audio is optional: if pygame isn't installed the game just runs silently.
# Install with:  pip install pygame
try:
    import pygame
    HAVE_PYGAME = True
except ImportError:
    HAVE_PYGAME = False

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------
CLASSES = ["Smoker", "Hunter", "Charger", "Jockey", "Spitter", "Boomer"]
PINNERS = {"Smoker", "Hunter", "Jockey", "Charger"}

# Defaults; the live values are kept in App.cfg and edited from the settings screen
DEFAULTS = {
    "spawn_timer": 20,                 # seconds of countdown after the last death of a hit
    "weights": [5, 10, 20, 60],        # relative odds that 1, 2, 3 or 4 infected die in one hit
    "gap_min": 500,                    # ms between individual deaths in one hit (min)
    "gap_max": 2000,                   # ms between individual deaths in one hit (max)
    "result_pause": 2000,              # ms the result stays up before the next hit starts
}

COLORS = {
    "Smoker": "#a7b0bc",
    "Boomer": "#c3d44a",
    "Hunter": "#4f8ef7",
    "Spitter": "#4fe08a",
    "Jockey": "#f5a524",
    "Charger": "#ef5350",
}

# Death sounds: put your wavs in a "sounds" folder next to this script.
# Rename these to whatever your real files are called.
SOUND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")
SOUND_FILES = {
    "Smoker": "smoker_death.wav",
    "Boomer": "boomer_death.wav",
    "Hunter": "hunter_death.wav",
    "Spitter": "spitter_death.wav",
    "Jockey": "jockey_death.wav",
    "Charger": "charger_death.wav",
}
# Event sounds (same "sounds" folder, same placeholder deal)
EVENT_SOUND_FILES = {
    "good": "result_good.wav",          # every prediction right
    "ok": "result_ok.wav",              # some right, some wrong
    "bad": "result_bad.wav",            # every prediction wrong
    "hit_ready": "hit_ready.wav",       # spawns resolved, "Hit ready"
    "hit_finished": "hit_finished.wav", # last infected of the hit has died
}
SFX_VOLUME = 0.4   # 0.0 - 1.0

BG = "#161922"
PANEL = "#232734"
VACANT = "#2d3242"
FG = "#e8eaf0"
GOOD = "#00ff66"
BAD = "#ff0000"
DIM = "#7d8599"


class App:
    def __init__(self, root):
        self.root = root
        root.title("Special Infected Spawn Simulator")
        root.configure(bg=BG)
        root.minsize(900, 660)

        # live settings (copied so defaults stay untouched)
        self.cfg = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}

        self.gen = 0                 # invalidates stale scheduled callbacks
        self.phase = "idle"          # idle | hit
        self.counting = False        # True once the post-hit countdown is running
        self.slots = [None] * 4      # class alive in each slot
        self.queue = []              # FIFO spawn queue (hidden from player)
        self.marks = [None] * 4      # None | "good" | "bad"
        self.vacant = []             # slot indices, in order they were vacated
        self.pending = []            # slots still scheduled to die this hit
        self.pred = []
        self.remaining = 0
        self.death_clear_id = None

        self.ez_mode = False         # log every death + show the spawn queue
        self.tank_mode = False       # what the player has toggled
        self.slot_count = 4          # slots actually in play (3 while tank mode is applied)

        self.muted = False
        self.sounds = {}
        self.init_audio()

        self.score = 0
        self.rounds = 0
        self.total_pred = 0
        self.total_correct = 0
        self.streak = 0
        self.best_streak = 0
        self.quads = 0

        # three screens, only one visible at a time
        self.menu_frame = tk.Frame(root, bg=BG)
        self.settings_frame = tk.Frame(root, bg=BG)
        self.mute_btns = []          # every mute button, kept in sync
        self.tank_btns = []          # (button, off_bg, off_fg) for every tank toggle
        self.ez_btns = []            # same, for the ez toggle
        self.game_frame = tk.Frame(root, bg=BG)
        self.build_menu()
        self.build_settings()
        self.build_ui()
        self.build_mute()
        self.show_screen(self.menu_frame)

    # -------------------------------------------------------------- audio
    def init_audio(self):
        if not HAVE_PYGAME:
            print("pygame not installed - sound disabled (pip install pygame)")
            return
        try:
            pygame.mixer.init()
        except pygame.error as e:
            print(f"Audio init failed - sound disabled ({e})")
            return
        for cls, fname in {**SOUND_FILES, **EVENT_SOUND_FILES}.items():
            path = os.path.join(SOUND_DIR, fname)
            if not os.path.isfile(path):
                print(f"Missing sound file for {cls}: {path}")
                continue
            try:
                snd = pygame.mixer.Sound(path)
                snd.set_volume(SFX_VOLUME)
                self.sounds[cls] = snd
            except pygame.error as e:
                print(f"Could not load {path}: {e}")

    def play_sound(self, key):
        snd = self.sounds.get(key)
        if snd and not self.muted:
            snd.play()

    def play_ready(self, gen):
        if gen == self.gen:               # skip if restarted / left for the menu
            self.play_sound("hit_ready")

    def play_death_sound(self, cls):
        self.play_sound(cls)

    def toggle_mute(self):
        self.muted = not self.muted
        if self.muted and HAVE_PYGAME and pygame.mixer.get_init():
            pygame.mixer.stop()          # cut off anything currently playing
        for b in self.mute_btns:
            b.config(text="\U0001F507" if self.muted else "\U0001F50A",
                     bg=COLORS["Charger"] if self.muted else PANEL,
                     activebackground=COLORS["Charger"] if self.muted else COLORS["Hunter"])

    # ----------------------------------------------------------- tank mode
    def toggle_tank(self):
        self.tank_mode = not self.tank_mode
        label = "Tank: ON" if self.tank_mode else "Tank: OFF"
        for b, bg0, fg0 in self.tank_btns:
            if self.tank_mode:
                b.config(text=label, bg=COLORS["Charger"], fg="#111",
                         activebackground=COLORS["Charger"])
            else:
                b.config(text=label, bg=bg0, fg=fg0, activebackground=bg0)
        if self.game_frame.winfo_ismapped():
            self.log(f"Tank mode {'ON' if self.tank_mode else 'OFF'} - "
                     "takes effect at the start of the next hit", "info")

    def make_tank_button(self, parent, **kw):
        b = tk.Button(parent, text="Tank: OFF", command=self.toggle_tank, **kw)
        self.tank_btns.append((b, b.cget("bg"), b.cget("fg")))
        return b

    # ------------------------------------------------------------- ez mode
    def toggle_ez(self):
        self.ez_mode = not self.ez_mode
        label = "Ez: ON" if self.ez_mode else "Ez: OFF"
        for b, bg0, fg0 in self.ez_btns:
            if self.ez_mode:
                b.config(text=label, bg=GOOD, fg="#111", activebackground=GOOD)
            else:
                b.config(text=label, bg=bg0, fg=fg0, activebackground=bg0)
        if self.ez_mode:
            self.queue_panel.pack(side="left", padx=(10, 0), anchor="n")
            self.refresh_queue()
        else:
            self.queue_panel.pack_forget()
        if self.game_frame.winfo_ismapped():
            if self.ez_mode:
                self.log("    geno :  ez", "good")
                self.log("Deaths are now logged and the spawn queue is shown.", "dim")
            else:
                self.log("Ez mode OFF", "dim")

    def make_ez_button(self, parent, **kw):
        b = tk.Button(parent, text="Ez: OFF", command=self.toggle_ez, **kw)
        self.ez_btns.append((b, b.cget("bg"), b.cget("fg")))
        return b

    def refresh_queue(self):
        """Draw the hidden spawn queue (front = next to spawn) when ez mode is on."""
        if not self.ez_mode:
            return
        tank = self.slot_count == 3
        for i, chip in enumerate(self.queue_chips):
            if i < len(self.queue):
                cls = self.queue[i]
                held = tank and cls == "Spitter"    # can't spawn while a tank is up
                chip.config(text=f"{i + 1}. {cls}" + (" (held)" if held else ""),
                            bg=COLORS[cls], fg="#111",
                            highlightbackground=BAD if held else BG)
                chip.grid(row=i, column=0, padx=2, pady=1)
            else:
                chip.grid_remove()

    def layout_slots(self):
        for f in self.slot_frames:
            f.pack_forget()
        for f in self.slot_frames[:self.slot_count]:
            f.pack(side="left", padx=6)

    def sync_tank(self):
        """Called at the start of each hit: apply a pending tank mode change."""
        if self.tank_mode and self.slot_count == 4:
            # entering tank mode: the 4th slot disappears
            if self.slots[3]:
                self.queue.append(self.slots[3])   # its infected goes back in the queue
                self.slots[3] = None
            self.slot_count = 3
            self.marks[3] = None
            self.log("*** TANK MODE: 3 slots, Spitters can't spawn ***", "info")
            self.layout_slots()
        elif not self.tank_mode and self.slot_count == 3:
            # leaving tank mode: the 4th slot returns empty and needs a spawn
            self.slot_count = 4
            self.marks = [None] * 4
            self.vacant = [3]
            self.log("*** TANK GONE: 4th slot is back and needs a spawn ***", "info")
            self.layout_slots()

    def take_spawns(self, k):
        """Pop k infected off the queue. In tank mode a Spitter is skipped
        and stays where it is, so it's still at the front after the tank."""
        actual = []
        held = False
        for _ in range(k):
            idx = 0
            if self.slot_count == 3:
                while idx < len(self.queue) - 1 and self.queue[idx] == "Spitter":
                    idx += 1
                    held = True
            actual.append(self.queue.pop(idx))
        if held:
            self.log("  (Spitter held at the front of the queue - tank is up)", "dim")
        return actual

    def build_mute(self):
        """One small square mute button on the root window, so it sits in the
        same spot (top left, under the score) on every screen."""
        b = tk.Button(self.root, text="\U0001F50A", command=self.toggle_mute,
                      font=("Segoe UI Emoji", 12), bg=PANEL, fg=FG,
                      activebackground=COLORS["Hunter"], activeforeground="#111",
                      bd=2, relief="raised")
        b.place(x=16, y=68, width=36, height=36)
        self.mute_btns.append(b)

    def place_mute(self, frame):
        """Upper-left corner on the menu/settings, under the score in the game."""
        y = 68 if frame is self.game_frame else 16
        for b in self.mute_btns:
            b.place(x=16, y=y, width=36, height=36)
            b.lift()

    # ------------------------------------------------------------ screens
    def show_screen(self, frame):
        for f in (self.menu_frame, self.settings_frame, self.game_frame):
            f.pack_forget()
        frame.pack(fill="both", expand=True)
        self.place_mute(frame)       # also keeps it above whichever screen is up

    def stop_game(self):
        """Stop everything that is scheduled and go idle."""
        self.gen += 1
        self.phase = "idle"
        if self.death_clear_id is not None:
            self.root.after_cancel(self.death_clear_id)
            self.death_clear_id = None

    def start_game(self):
        self.show_screen(self.game_frame)
        self.new_game()

    def go_menu(self):
        self.stop_game()
        self.show_screen(self.menu_frame)

    # --------------------------------------------------------------- menu
    def build_menu(self):
        m = self.menu_frame
        box = tk.Frame(m, bg=BG)
        box.place(relx=0.5, rely=0.45, anchor="center")

        tk.Label(box, text="SI Spawn Simulator", font=("Segoe UI", 34, "bold"),
                 bg=BG, fg=FG).pack(pady=(0, 30))
        # tk.Label(box, text="Special Infected Spawn Predictor",
        #          font=("Segoe UI", 16), bg=BG, fg="#ffd166").pack(pady=(0, 30))

        big = dict(width=20, height=2, font=("Segoe UI", 14, "bold"),
                   bg=PANEL, fg=FG, activebackground=COLORS["Hunter"],
                   activeforeground="#111", bd=3)
        tk.Button(box, text="Start", command=self.start_game, **big).pack(pady=6)
        tk.Button(box, text="Settings", command=self.open_settings, **big).pack(pady=6)
        self.make_tank_button(box, **big).pack(pady=6)
        self.make_ez_button(box, **big).pack(pady=6)
        tk.Button(box, text="Quit", command=self.root.destroy, **big).pack(pady=6)

        tk.Label(m, text="by ∇", font=("Segoe UI", 10), bg=BG, fg=DIM
                 ).pack(side="bottom", pady=10)

    # ----------------------------------------------------------- settings
    def build_settings(self):
        s = self.settings_frame
        box = tk.Frame(s, bg=BG)
        box.place(relx=0.5, rely=0.45, anchor="center")

        tk.Label(box, text="SETTINGS", font=("Segoe UI", 26, "bold"),
                 bg=BG, fg=FG).pack(pady=(0, 16))

        self.vars = {
            "spawn_timer": tk.StringVar(),
            "w1": tk.StringVar(), "w2": tk.StringVar(),
            "w3": tk.StringVar(), "w4": tk.StringVar(),
            "gap_min": tk.StringVar(), "gap_max": tk.StringVar(),
            "result_pause": tk.StringVar(),
        }

        def row(label, var, lo, hi, inc=1):
            f = tk.Frame(box, bg=BG)
            f.pack(fill="x", pady=4)
            tk.Label(f, text=label, font=("Segoe UI", 12), bg=BG, fg=FG,
                     width=34, anchor="w").pack(side="left")
            tk.Spinbox(f, from_=lo, to=hi, increment=inc, textvariable=var, width=7,
                       font=("Segoe UI", 12), justify="center").pack(side="left")

        def header(text):
            tk.Label(box, text=text, font=("Segoe UI", 9, "bold"),
                     bg=BG, fg=DIM).pack(anchor="w", pady=(12, 0))

        header("SPAWN TIMER")
        row("Countdown after last death (seconds)", self.vars["spawn_timer"], 1, 120)

        header("DEATH COUNT WEIGHTS  (relative odds per hit)")
        for n in range(1, 5):
            row(f"{n} infected die" if n == 1 else f"{n} infected die",
                self.vars[f"w{n}"], 0, 100)

        header("DELAY BETWEEN DEATHS IN A HIT")
        row("Minimum (ms)", self.vars["gap_min"], 0, 10000, 100)
        row("Maximum (ms)", self.vars["gap_max"], 0, 10000, 100)

        header("PAUSE AFTER PREDICTION RESULT")
        row("Time before the next hit starts (ms)", self.vars["result_pause"], 0, 30000, 100)

        self.settings_err = tk.Label(box, text="", font=("Segoe UI", 11, "bold"),
                                     bg=BG, fg=BAD)
        self.settings_err.pack(pady=(12, 0))

        btns = tk.Frame(box, bg=BG)
        btns.pack(pady=10)
        tk.Button(btns, text="Save & Back", width=14, height=2,
                  font=("Segoe UI", 11, "bold"), command=self.save_settings
                  ).pack(side="left", padx=6)
        tk.Button(btns, text="Reset defaults", width=14, height=2,
                  font=("Segoe UI", 11), command=self.reset_settings
                  ).pack(side="left", padx=6)

    def load_settings_into_vars(self, cfg):
        self.vars["spawn_timer"].set(cfg["spawn_timer"])
        for n in range(4):
            self.vars[f"w{n + 1}"].set(cfg["weights"][n])
        self.vars["gap_min"].set(cfg["gap_min"])
        self.vars["gap_max"].set(cfg["gap_max"])
        self.vars["result_pause"].set(cfg["result_pause"])

    def open_settings(self):
        self.load_settings_into_vars(self.cfg)
        self.settings_err.config(text="")
        self.show_screen(self.settings_frame)

    def reset_settings(self):
        self.load_settings_into_vars(DEFAULTS)
        self.settings_err.config(text="")

    def save_settings(self):
        try:
            timer = int(self.vars["spawn_timer"].get())
            weights = [int(self.vars[f"w{n}"].get()) for n in range(1, 5)]
            gmin = int(self.vars["gap_min"].get())
            gmax = int(self.vars["gap_max"].get())
            pause = int(self.vars["result_pause"].get())
        except ValueError:
            self.settings_err.config(text="All fields must be whole numbers.")
            return
        if timer < 1:
            self.settings_err.config(text="Spawn timer must be at least 1 second.")
            return
        if any(w < 0 for w in weights) or sum(weights) == 0:
            self.settings_err.config(text="Weights must be >= 0 and not all zero.")
            return
        if gmin < 0 or gmin > gmax:
            self.settings_err.config(text="Min delay must be >= 0 and <= max delay.")
            return
        if pause < 0:
            self.settings_err.config(text="Result pause must be >= 0.")
            return
        self.cfg.update(spawn_timer=timer, weights=weights, gap_min=gmin, gap_max=gmax,
                        result_pause=pause)
        self.show_screen(self.menu_frame)

    # ------------------------------------------------------------------ UI
    def build_ui(self):
        r = self.game_frame
        top = tk.Frame(r, bg=BG)
        top.pack(fill="x", padx=16, pady=(14, 4))

        self.score_lbl = tk.Label(top, text="Score: 0", font=("Segoe UI", 26, "bold"),
                                  bg=BG, fg=FG)
        self.score_lbl.pack(side="left")
        self.stats_lbl = tk.Label(top, text="", font=("Segoe UI", 11), bg=BG,
                                  fg="#9aa3b5", justify="right")
        self.stats_lbl.pack(side="right")

        self.status_lbl = tk.Label(r, text="", font=("Segoe UI", 20, "bold"),
                                   bg=BG, fg="#ffd166")
        self.status_lbl.pack(pady=(6, 0))

        # Slots
        tk.Label(r, text="ENEMY INFECTED SLOTS", font=("Segoe UI", 9, "bold"),
                 bg=BG, fg=DIM).pack()
        area = tk.Frame(r, bg=BG)
        area.pack(padx=16, pady=(2, 12))
        slot_row = tk.Frame(area, bg=BG)
        slot_row.pack(side="left")
        self.slot_row = slot_row

        # spawn queue panel (only packed while ez mode is on)
        self.queue_panel = tk.Frame(area, bg=BG)
        tk.Label(self.queue_panel, text="SPAWN QUEUE",
                 font=("Segoe UI", 9, "bold"), bg=BG, fg=DIM).pack()
        chip_box = tk.Frame(self.queue_panel, bg=BG)
        chip_box.pack()
        self.queue_chips = [
            tk.Label(chip_box, text="", width=17, font=("Segoe UI", 9, "bold"),
                     highlightthickness=2, highlightbackground=BG)
            for _ in range(6)]

        # Size the panel to fit a full queue (6 chips) using the real font/DPI
        # metrics, then lock it so the layout doesn't jump as the queue changes.
        for k, chip in enumerate(self.queue_chips):
            chip.config(text="6. Spitter (held)")
            chip.grid(row=k, column=0, padx=2, pady=1)
        self.queue_panel.update_idletasks()
        need_w = self.queue_panel.winfo_reqwidth()
        need_h = self.queue_panel.winfo_reqheight() + 6
        for chip in self.queue_chips:
            chip.grid_remove()
            chip.config(text="")
        self.queue_panel.pack_propagate(False)
        self.queue_panel.config(width=need_w, height=need_h)
        self.slot_frames, self.slot_labels = [], []
        for i in range(4):
            f = tk.Frame(slot_row, bg=VACANT, width=150, height=84,
                         highlightthickness=4, highlightbackground=BG)
            f.pack_propagate(False)
            lbl = tk.Label(f, text="", font=("Segoe UI", 15, "bold"), bg=VACANT, fg=FG)
            lbl.pack(expand=True, fill="both")
            self.slot_frames.append(f)
            self.slot_labels.append(lbl)
        self.layout_slots()
        self.death_lbl = tk.Label(r, text="", font=("Segoe UI", 13, "bold"),
                                  bg=BG, fg=BAD, height=1)
        self.death_lbl.pack(pady=(0, 6))

        # Class buttons
        tk.Label(r, text="YOUR PREDICTION  (click to select / deselect)",
                 font=("Segoe UI", 9, "bold"), bg=BG, fg=DIM).pack()
        btn_row = tk.Frame(r, bg=BG)
        btn_row.pack(padx=16, pady=(2, 10))
        self.class_btns = {}
        for c in CLASSES:
            b = tk.Button(btn_row, text=c, width=11, height=3,
                          font=("Segoe UI", 11, "bold"), relief="raised", bd=3,
                          command=lambda c=c: self.toggle(c))
            b.pack(side="left", padx=4)
            self.class_btns[c] = b

        # Actions
        act = tk.Frame(r, bg=BG)
        act.pack(pady=4)
        tk.Button(act, text="Restart", width=10, command=self.new_game,
                  font=("Segoe UI", 10)).pack(side="left", padx=5)

        self.clear_btn = tk.Button(act, text="Clear picks", width=11, command=self.clear_pred,
                                   font=("Segoe UI", 10), state="disabled")
        self.clear_btn.pack(side="left", padx=5)

        self.skip_btn = tk.Button(act, text="Skip countdown", width=14, command=self.skip,
                                  font=("Segoe UI", 10, "bold"), state="disabled")
        self.skip_btn.pack(side="left", padx=5)

        self.pause_btn = tk.Button(act, text="| |", width=10, command=self.pause,
                                   font=("Segoe UI", 10, "bold"))
        self.pause_btn.pack(side="left", padx=5)

        self.make_tank_button(act, width=12, font=("Segoe UI", 10)).pack(side="left", padx=5)
        self.make_ez_button(act, width=10, font=("Segoe UI", 10)).pack(side="left", padx=5)

        tk.Button(act, text="Menu", width=10, command=self.go_menu,
                  font=("Segoe UI", 10)).pack(side="left", padx=5)

        # Log
        log_frame = tk.Frame(r, bg=BG)
        log_frame.pack(fill="both", expand=True, padx=16, pady=(10, 14))
        self.log_box = tk.Text(log_frame, height=10, bg=PANEL, fg=FG, bd=0,
                               font=("Consolas", 10), state="disabled", wrap="word")
        sb = tk.Scrollbar(log_frame, command=self.log_box.yview)
        self.log_box.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.log_box.pack(side="left", fill="both", expand=True)
        self.log_box.tag_config("good", foreground=GOOD)
        self.log_box.tag_config("bad", foreground=BAD)
        self.log_box.tag_config("info", foreground="#ffd166")
        self.log_box.tag_config("dim", foreground=DIM)

    # --------------------------------------------------------------- helpers
    def log(self, text, tag=None):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text + "\n", tag)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def refresh_stats(self):
        self.score_lbl.config(
            text=f"Score: {self.score}",
            fg=GOOD if self.score > 0 else (BAD if self.score < 0 else FG))
        acc = (100 * self.total_correct / self.total_pred) if self.total_pred else 0
        self.stats_lbl.config(
            text=f"Hits: {self.rounds}   Accuracy: {acc:.0f}% "
                 f"({self.total_correct}/{self.total_pred})\n"
                 f"Perfect streak: {self.streak} (best {self.best_streak})   "
                 f"Quads: {self.quads}")

    def refresh_slots(self):
        for i in range(4):
            cls = self.slots[i]
            if cls:
                bg, text = COLORS[cls], cls
            elif i in self.vacant:
                j = self.vacant.index(i)
                if j < len(self.pred):
                    bg, text = COLORS[self.pred[j]], f"{self.pred[j]} ?"
                else:
                    bg, text = VACANT, "- vacant -"
            else:
                bg, text = VACANT, "- vacant -"
            border = {"good": GOOD, "bad": BAD}.get(self.marks[i], BG)
            self.slot_frames[i].config(bg=bg, highlightbackground=border)
            self.slot_labels[i].config(bg=bg, text=text,
                                       fg="#111" if bg != VACANT else FG)
        self.refresh_queue()

    def refresh_buttons(self):
        enabled = self.phase == "hit"
        for c, b in self.class_btns.items():
            selected = c in self.pred
            b.config(
                state="normal" if enabled else "disabled",
                bg=COLORS[c] if selected else PANEL,
                fg="#111" if selected else FG,
                activebackground=COLORS[c],
                relief="sunken" if selected else "raised",
                disabledforeground="#59607a")
        self.clear_btn.config(state="normal" if enabled and self.pred else "disabled")
        self.skip_btn.config(state="normal" if self.phase == "hit" else "disabled")

    def set_timer_text(self, label):
        urgent = self.counting and self.remaining <= 5 and self.remaining > 0
        self.status_lbl.config(text=label, fg=BAD if urgent else "#ffd166")

    def gap(self):
        return random.randint(self.cfg["gap_min"], self.cfg["gap_max"])

    # ------------------------------------------------------------ game flow
    def new_game(self):
        self.gen += 1
        self.phase = "hit"
        self.score = self.rounds = self.total_pred = self.total_correct = 0
        self.streak = self.best_streak = self.quads = 0
        self.marks = [None] * 4
        self.vacant, self.pending, self.pred = [], [], []
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")
        self.pause_btn.config(text="| |")
        self.death_lbl.config(text="")

        order = random.sample(CLASSES, len(CLASSES))
        if self.tank_mode:
            # 3 slots, and the Spitter starts in the queue (it can't spawn)
            self.slot_count = 3
            others = [c for c in order if c != "Spitter"]
            self.slots = others[:3] + [None]
            self.queue = others[3:]
            self.queue.insert(random.randint(0, len(self.queue)), "Spitter")
            self.log("(Tank mode is on)", "info")
        else:
            self.slot_count = 4
            # the opening four are the first hit, so they can't be a quad
            while all(c in PINNERS for c in order[:4]):
                order = random.sample(CLASSES, len(CLASSES))
            self.slots = order[:4]
            self.queue = order[4:]
        self.layout_slots()
        self.log("=== New simulation ===", "info")
        if self.ez_mode:
            self.log("  geno :  ez", "good")
        self.log("Opening spawns (in order): " + ", ".join(c for c in self.slots if c))
        self.check_quad()
        self.refresh_stats()
        self.refresh_slots()
        self.refresh_buttons()
        self.begin_hit()

    def check_quad(self):
        if self.slot_count == 4 and all(c in PINNERS for c in self.slots):
            self.quads += 1
            self.log("  >> QUAD!", "info")

    # -- the hit + spawn countdown ------------------------------------
    def begin_hit(self, expected_gen=None):
        if expected_gen is not None and expected_gen != self.gen:
            return                    # stale call (restart / menu happened)
        if self.phase != "hit":
            return
        self.gen += 1                 # cancel any stale callbacks
        gen = self.gen
        self.counting = False
        self.pred = []
        self.vacant = []
        self.sync_tank()              # apply a pending tank on/off change

        alive_idx = [i for i in range(4) if self.slots[i]]
        n = random.choices([1, 2, 3, 4], weights=self.cfg["weights"])[0]
        n = min(n, len(alive_idx))
        self.pending = random.sample(alive_idx, n)
        self.rounds += 1
        self.log(f"--- Hit #{self.rounds}: {n} infected going down ---", "dim")
        self.set_timer_text("Infected are hitting ...")
        self.refresh_slots()
        self.refresh_buttons()
        # first death after a short delay so the previous result stays visible
        self.root.after(self.gap(), lambda: self.kill_next(gen))

    def apply_death(self, i, sound=True):
        if not self.vacant:           # first death clears last round's markers
            self.marks = [None] * 4
        cls = self.slots[i]
        self.slots[i] = None
        self.vacant.append(i)
        self.queue.append(cls)        # dead class goes to the back of the queue
        self.show_death(f"{cls} died")
        if self.ez_mode:
            self.log(f"    {cls} died", "bad")
        if sound:
            self.play_death_sound(cls)

    def show_death(self, text):
        # a new death replaces the old one and restarts the 3s timer
        if self.death_clear_id is not None:
            self.root.after_cancel(self.death_clear_id)
        self.death_lbl.config(text=text)
        self.death_clear_id = self.root.after(3000, self.clear_death)

    def clear_death(self):
        self.death_lbl.config(text="")
        self.death_clear_id = None

    def kill_next(self, gen):
        if gen != self.gen or self.phase != "hit" or not self.pending:
            return
        self.apply_death(self.pending.pop(0))
        self.refresh_slots()
        self.refresh_buttons()
        if self.pending:
            self.root.after(self.gap(), lambda: self.kill_next(gen))
        else:
            self.play_sound("hit_finished")   # last infected of the hit is down
            self.start_countdown(gen)         # countdown begins only after the hit

    def start_countdown(self, gen):
        if gen != self.gen or self.phase != "hit":
            return
        self.counting = True
        self.remaining = self.cfg["spawn_timer"]
        self.tick_spawn(gen)

    def tick_spawn(self, gen):
        if gen != self.gen or self.phase != "hit":
            return
        if self.remaining <= 0:
            self.resolve()
            return
        self.set_timer_text(f"Hit in {self.remaining}s")
        self.remaining -= 1
        self.root.after(1000, self.tick_spawn, gen)

    # -- player input --------------------------------------------------
    def toggle(self, cls):
        if self.phase != "hit":
            return
        if cls in self.pred:
            self.pred.remove(cls)
        elif len(self.pred) < len(self.vacant):
            self.pred.append(cls)
        self.refresh_slots()
        self.refresh_buttons()

    def clear_pred(self):
        if self.phase == "hit":
            self.pred = []
            self.refresh_slots()
            self.refresh_buttons()

    def skip(self):
        if self.phase == "hit":
            self.remaining = 0

    def pause(self):
        self.phase = "idle" if self.phase == "hit" else "hit"
        self.pause_btn.config(text="▶" if self.phase == "idle" else "| |")
        self.refresh_buttons()
        if self.phase == "idle":
            return
        if self.remaining > 0:
            self.tick_spawn(self.gen)
        elif self.pending:
            self.kill_next(self.gen)
        else:
            self.begin_hit()

    # -- auto submit ---------------------------------------------------
    def resolve(self):
        if self.phase != "hit":
            return
        self.gen += 1                 # cancel pending ticks / deaths
        while self.pending:           # finish any deaths not yet shown
            self.apply_death(self.pending.pop(0), sound=False)   # skipped: stay quiet

        k = len(self.vacant)
        actual = self.take_spawns(k)                     # front of FIFO queue
        picks = list(self.pred)
        correct = 0
        for slot, cls in zip(self.vacant, actual):
            self.slots[slot] = cls
            if cls in picks:
                self.marks[slot] = "good"
                correct += 1
            else:
                self.marks[slot] = "bad"
        wrong = k - correct           # wrong picks + unfilled slots
        unfilled = k - len(picks)
        delta = correct - wrong

        self.score += delta
        self.total_pred += k
        self.total_correct += correct
        if correct == k:
            self.streak += 1
            self.best_streak = max(self.best_streak, self.streak)
        else:
            self.streak = 0

        sign = "+" if delta >= 0 else ""
        self.log("You predicted: " + (", ".join(picks) if picks else "(nothing)"))
        extra = f", {unfilled} unfilled" if unfilled else ""
        self.log(f"Actual spawns: {', '.join(actual)}   "
                 f"-> {correct} right, {wrong} wrong{extra} ({sign}{delta})",
                 "good" if delta > 0 else ("bad" if delta < 0 else None))
        self.check_quad()

        # result sound: all right / mixed / all wrong
        if correct == k:
            self.play_sound("good")
        elif correct == 0:
            self.play_sound("bad")
        else:
            self.play_sound("ok")

        self.vacant, self.pred = [], []
        self.refresh_stats()
        self.refresh_slots()
        self.set_timer_text("Hit ready")
        g = self.gen
        # "hit ready" sound, slightly after the result sound so they don't pile up
        pause = self.cfg["result_pause"]
        self.root.after(pause, lambda: self.play_ready(g))
        self.root.after(pause, lambda: self.begin_hit(g))   # guarded against restart/menu


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()