"""
CrowdWise - Fest Crowd & Queue Analyzer
Course: Computational Thinking and Programming (2026CSAE100)

Modules in this file
  1. Object model      : Counter (base) + RegistrationDesk, FoodStall, GamingArena,
                         MainStageGate, InfoDesk (inheritance / polymorphism)
  2. Data ingestion    : load_counters(), run_simulation(), log_manual_entry()
  3. Logic engine      : calculate_wait_time(), flag_peak_hours(), summarise_counters()
  4. Decision support  : generate_suggestions(), write_report(), draw_charts()
  5. User interface    : menu-driven CLI with validated input
"""

import csv
import math
import os
import random
from collections import deque, defaultdict

DATA_DIR = "data"
CONFIG_FILE = os.path.join(DATA_DIR, "counters.csv")
LOG_FILE = os.path.join(DATA_DIR, "crowd_log.csv")
REPORT_FILE = os.path.join("output", "crowdwise_report.txt")
LOG_FIELDS = ["time", "counter", "source", "arrivals", "served",
              "queue_len", "servers", "est_wait"]

OPEN_MIN, CLOSE_MIN = 10 * 60, 20 * 60      # fest runs 10:00 - 20:00
LOG_EVERY = 10                               # minutes between log rows
PEAK_FACTOR = 1.3                            # hour is "peak" if >= 1.3 x average
VALID_SOURCES = ("sim", "manual")            # allowed values of the log column "source"


# ----------------------------------------------------------------------------
# 1. OBJECT MODEL
# ----------------------------------------------------------------------------
class Counter:
    """A service point (desk, stall, gate) with a FIFO queue."""

    kind = "Counter"

    def __init__(self, name, servers, rate, max_wait, base_arrivals):
        self.name = name
        self._servers = servers            # staff/volunteers serving
        self._rate = rate                  # people served per server per minute
        self.max_wait = max_wait           # acceptable waiting time (minutes)
        self.base_arrivals = base_arrivals # average arrivals per minute
        self._queue = deque()              # FIFO line (arrival minute of each person)
        self._credit = 0.0                 # fractional service capacity carried over

    # --- encapsulated access -------------------------------------------------
    @property
    def servers(self):
        return self._servers

    def set_servers(self, n):
        if n < 1:
            raise ValueError("A counter needs at least 1 server")
        self._servers = n

    @property
    def rate(self):
        return self._rate

    @property
    def queue_length(self):
        return len(self._queue)

    # --- behaviour -----------------------------------------------------------
    def arrival_profile(self, hour):
        """Crowd multiplier for a given hour. Overridden by subclasses."""
        return 1.0

    def arrive(self, n, minute):
        for _ in range(n):
            self._queue.append(minute)

    def serve_one_minute(self):
        """Serve people for one simulated minute; returns number served."""
        self._credit += self._servers * self._rate * random.uniform(0.85, 1.15)
        served = 0
        while self._credit >= 1 and self._queue:
            self._queue.popleft()          # FIFO: first in, first out
            self._credit -= 1
            served += 1
        if not self._queue:
            self._credit = min(self._credit, 1.0)   # idle staff do not bank capacity
        return served

    def estimated_wait(self):
        return calculate_wait_time(self.queue_length, self._servers, self._rate)

    def describe(self):
        return f"{self.name} ({self.kind}): {self._servers} servers"


class RegistrationDesk(Counter):
    kind = "Registration"

    def arrival_profile(self, hour):           # morning rush
        return 1.7 if 10 <= hour < 12 else 0.7


class FoodStall(Counter):
    kind = "Food"

    def arrival_profile(self, hour):           # lunch and dinner rush
        if 12 <= hour < 14:
            return 2.0
        if 17 <= hour < 19:
            return 1.5
        return 0.6


class GamingArena(Counter):
    kind = "Gaming"

    def arrival_profile(self, hour):           # afternoon
        return 1.8 if 15 <= hour < 18 else 0.7


class MainStageGate(Counter):
    kind = "Stage Gate"

    def arrival_profile(self, hour):           # evening concert
        return 2.2 if 18 <= hour < 20 else 0.5


class InfoDesk(Counter):
    kind = "Info"                               # steady, light traffic


COUNTER_TYPES = {"Registration": RegistrationDesk, "Food": FoodStall,
                 "Gaming": GamingArena, "Stage Gate": MainStageGate,
                 "Info": InfoDesk}

DEFAULT_CONFIG = [
    # name, type, servers, rate/server/min, max_wait, base arrivals/min
    ["Registration Desk", "Registration", 4, 0.75, 10, 2.0],
    ["Food Court", "Food", 5, 0.5, 15, 1.5],
    ["Gaming Arena", "Gaming", 6, 0.1, 20, 0.38],
    ["Main Stage Gate", "Stage Gate", 5, 1.2, 8, 3.0],
    ["Help Desk", "Info", 3, 0.7, 10, 0.5],
]


# ----------------------------------------------------------------------------
# 2. DATA INGESTION
# ----------------------------------------------------------------------------
def minute_to_text(m):
    return f"{m // 60:02d}:{m % 60:02d}"


def text_to_minute(t):
    """'13:05' -> 785. Slices the HH and MM parts out of the text."""
    return int(t[:2]) * 60 + int(t[3:])


def ensure_config():
    """Create the counter configuration file if it does not exist."""
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["name", "type", "servers", "rate", "max_wait", "base_arrivals"])
            w.writerows(DEFAULT_CONFIG)


def load_counters():
    """Read counters.csv and build Counter objects. Bad rows are skipped."""
    ensure_config()
    counters = []
    try:
        with open(CONFIG_FILE, newline="") as f:
            for row in csv.DictReader(f):
                try:
                    cls = COUNTER_TYPES[row["type"]]
                    counters.append(cls(row["name"], int(row["servers"]),
                                        float(row["rate"]), float(row["max_wait"]),
                                        float(row["base_arrivals"])))
                except (KeyError, ValueError):
                    print(f"  [warning] skipped invalid config row: {row}")
    except OSError as err:
        print(f"  [error] cannot read {CONFIG_FILE}: {err}")
    return counters


def poisson(lam):
    """Random arrivals in one minute (Knuth's algorithm, no libraries needed)."""
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= random.random()
        if p <= limit:
            return k
        k += 1


def run_simulation(counters, seed=None, save=True):
    """Simulate 10:00-20:00 minute by minute; write snapshots to crowd_log.csv."""
    if seed is not None:
        random.seed(seed)
    rows = []
    acc = {c.name: {"arr": 0, "srv": 0} for c in counters}
    for minute in range(OPEN_MIN, CLOSE_MIN):
        hour = minute // 60
        for c in counters:
            n = poisson(c.base_arrivals * c.arrival_profile(hour))
            c.arrive(n, minute)
            acc[c.name]["arr"] += n
            acc[c.name]["srv"] += c.serve_one_minute()
        if (minute + 1 - OPEN_MIN) % LOG_EVERY == 0:
            stamp = minute_to_text(minute + 1)
            for c in counters:
                rows.append({"time": stamp, "counter": c.name, "source": "sim",
                             "arrivals": acc[c.name]["arr"], "served": acc[c.name]["srv"],
                             "queue_len": c.queue_length, "servers": c.servers,
                             "est_wait": round(c.estimated_wait(), 1)})
                acc[c.name] = {"arr": 0, "srv": 0}
    if save:
        save_log(rows)
    return rows


def save_log(rows):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(LOG_FILE, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        w.writeheader()
        w.writerows(rows)


def load_log():
    """Return log rows with numbers converted. Returns [] if no log yet."""
    rows = []
    try:
        with open(LOG_FILE, newline="") as f:
            for r in csv.DictReader(f):
                try:
                    if r["source"] not in VALID_SOURCES:
                        continue            # unknown source -> treat line as corrupted
                    rows.append({"time": r["time"], "counter": r["counter"],
                                 "source": r["source"],
                                 "arrivals": int(r["arrivals"]), "served": int(r["served"]),
                                 "queue_len": int(r["queue_len"]), "servers": int(r["servers"]),
                                 "est_wait": float(r["est_wait"])})
                except (KeyError, ValueError):
                    continue            # ignore corrupted line
    except FileNotFoundError:
        pass
    return rows


def log_manual_entry(counter, time_text, arrivals, queue_len, rate):
    """Append one manually observed entry (e.g. volunteer counts the line)."""
    wait = calculate_wait_time(queue_len, counter.servers, rate)
    row = {"time": time_text, "counter": counter.name, "source": "manual",
           "arrivals": arrivals, "served": 0, "queue_len": queue_len,
           "servers": counter.servers, "est_wait": round(wait, 1)}
    exists = os.path.exists(LOG_FILE)
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(LOG_FILE, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if not exists:
            w.writeheader()
        w.writerow(row)
    return row


# ----------------------------------------------------------------------------
# 3. LOGIC ENGINE
# ----------------------------------------------------------------------------
def calculate_wait_time(queue_len, servers, rate):
    """Estimated wait (minutes) = people in line / total service speed."""
    if servers <= 0 or rate <= 0:
        raise ValueError("servers and rate must be positive")
    if queue_len < 0:
        raise ValueError("queue length cannot be negative")
    return queue_len / (servers * rate)


def flag_peak_hours(rows, counter_name=None):
    """Return (hourly_totals, peak_hours). An hour is a peak if its arrivals are
    at least PEAK_FACTOR times the average hourly arrivals."""
    hourly = defaultdict(int)
    for r in rows:
        if counter_name and r["counter"] != counter_name:
            continue
        # a log stamp marks the END of its interval, so subtract 1 minute
        hourly[(text_to_minute(r["time"]) - 1) // 60] += r["arrivals"]
    if not hourly:
        return {}, []
    avg = sum(hourly.values()) / len(hourly)
    peaks = sorted(h for h, v in hourly.items() if v >= PEAK_FACTOR * avg)
    return dict(sorted(hourly.items())), peaks


def organise_by_counter(rows):
    """Group log rows by counter name: {name: [row, row, ...]} (a dictionary of lists)."""
    grouped = {}
    for r in rows:
        if r["counter"] not in grouped:
            grouped[r["counter"]] = []
        grouped[r["counter"]].append(r)
    return grouped


def first_breach(counter_rows, limit):
    """Time stamp of the first interval whose wait is over the limit (None if never)."""
    found = None
    for r in counter_rows:
        if r["est_wait"] <= limit:
            continue                    # still fine - look at the next interval
        found = r["time"]
        break                           # answer found - no need to read the rest
    return found


def shared_peaks(summary):
    """Pairs of counters that are busy in the same hours (set intersection)."""
    names = list(summary)
    pairs = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            common = set(summary[names[i]]["peak_hours"]) & set(summary[names[j]]["peak_hours"])
            if common:
                pairs.append((names[i], names[j], sorted(common)))
    return pairs


def summarise_counters(rows, counters):
    """Per-counter statistics used by the report, the charts and the suggestions."""
    limits = {c.name: c.max_wait for c in counters}
    summary = {}
    grouped = organise_by_counter(rows)
    for name, limit in limits.items():
        mine = grouped.get(name, [])
        if not mine:
            continue
        waits = [r["est_wait"] for r in mine]
        hourly, peaks = flag_peak_hours(rows, name)
        worst = max(mine, key=lambda r: r["est_wait"])
        summary[name] = {
            "arrivals": sum(r["arrivals"] for r in mine),
            "served": sum(r["served"] for r in mine),
            "avg_wait": sum(waits) / len(waits),
            "max_wait": worst["est_wait"],
            "worst_time": worst["time"],
            "max_queue": max(r["queue_len"] for r in mine),
            "breaches": sum(1 for w in waits if w > limit),
            "intervals": len(mine),
            "limit": limit,
            "peak_hours": peaks,
            "servers": mine[0]["servers"],
            "peak_rate": max(hourly.values()) / 60,      # people per minute
            "first_breach": first_breach(mine, limit),
        }
    return summary


# ----------------------------------------------------------------------------
# 4. DECISION SUPPORT
# ----------------------------------------------------------------------------
def classify(avg_wait, max_wait, limit):
    """Decision tree for a counter's status (nested conditions)."""
    if max_wait > 2 * limit:
        return "CRITICAL"
    if max_wait > limit:
        return "CONGESTED"
    if avg_wait <= 0.15 * limit:
        return "UNDERUSED"
    return "NORMAL"


def servers_needed(peak_rate, rate, target_utilisation=0.9):
    """Servers required so that service speed keeps up with the peak arrival rate."""
    return math.ceil(peak_rate / (rate * target_utilisation))


def recommended_extra(rows, counters):
    """{counter name: extra staff needed} for every CONGESTED or CRITICAL counter."""
    summary = summarise_counters(rows, counters)
    extra = {}
    for c in counters:
        s = summary.get(c.name)
        if s is None:
            continue
        if classify(s["avg_wait"], s["max_wait"], s["limit"]) in ("CONGESTED", "CRITICAL"):
            extra[c.name] = max(1, servers_needed(s["peak_rate"], c.rate) - s["servers"])
    return extra


def generate_suggestions(rows, counters):
    """Rule-based allocation: congested counters are served worst-first, and staff
    are moved only from counters within their limits and with non-overlapping peaks."""
    summary = summarise_counters(rows, counters)
    needed = recommended_extra(rows, counters)
    # donors = counters that never breached their limit; each may give at most
    # half of its servers, and only if its own peak hours do not overlap
    spare = {n: s["servers"] // 2 for n, s in summary.items()
             if classify(s["avg_wait"], s["max_wait"], s["limit"]) in ("UNDERUSED", "NORMAL")
             and s["servers"] > 1}
    problems = [(n, s) for n, s in summary.items()
                if classify(s["avg_wait"], s["max_wait"], s["limit"]) in ("CONGESTED", "CRITICAL")]
    problems.sort(key=lambda p: p[1]["max_wait"] / p[1]["limit"], reverse=True)

    suggestions = []
    for name, s in problems:
        status = classify(s["avg_wait"], s["max_wait"], s["limit"])
        extra = needed[name]
        window = ", ".join(f"{h:02d}:00-{h + 1:02d}:00" for h in s["peak_hours"]) or "peak time"
        msg = (f"[{status}] {name}: wait reached {s['max_wait']} min at {s['worst_time']} "
               f"(limit {s['limit']:.0f}, first exceeded at {s['first_breach']}). Add {extra} volunteer(s) during {window}.")
        moves = []
        for donor in spare:
            if set(summary[donor]["peak_hours"]) & set(s["peak_hours"]):
                continue            # donor is busy at the same time - do not take staff
            take = min(extra, spare[donor])
            if take > 0:
                moves.append(f"{take} from {donor}")
                spare[donor] -= take
                extra -= take
        if moves:
            msg += " Move " + " and ".join(moves) + "."
        if extra > 0:
            msg += f" Still short by {extra}: recruit extra volunteers or open another counter."
        suggestions.append(msg)
    if not suggestions:
        suggestions.append("All counters are within safe wait limits. No action needed.")
    return suggestions


def write_report(rows, counters):
    """Create a text report and return its path."""
    summary = summarise_counters(rows, counters)
    os.makedirs(os.path.dirname(REPORT_FILE), exist_ok=True)
    lines = ["CROWDWISE - FEST CROWD & QUEUE REPORT", "=" * 70, ""]
    lines.append(f"{'Counter':<20}{'Arrivals':>9}{'Served':>8}{'AvgWait':>9}"
                 f"{'MaxWait':>9}{'Limit':>7}{'Breach%':>9}  Status")
    for name, s in summary.items():
        status = classify(s["avg_wait"], s["max_wait"], s["limit"])
        pct = 100 * s["breaches"] / s["intervals"]
        lines.append(f"{name:<20}{s['arrivals']:>9}{s['served']:>8}{s['avg_wait']:>9.1f}"
                     f"{s['max_wait']:>9.1f}{s['limit']:>7.0f}{pct:>8.0f}%  {status}")
    lines += ["", "PEAK HOURS", "-" * 70]
    for name, s in summary.items():
        hrs = ", ".join(f"{h:02d}:00" for h in s["peak_hours"]) or "none"
        lines.append(f"{name:<20}{hrs}")
    lines += ["", "RECOMMENDATIONS", "-" * 70] + generate_suggestions(rows, counters)
    with open(REPORT_FILE, "w") as f:
        f.write("\n".join(lines) + "\n")
    return REPORT_FILE


def draw_charts(rows, counters):
    """Save wait-time line chart and hourly-arrivals bar chart (matplotlib)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    os.makedirs("output", exist_ok=True)
    names = [c.name for c in counters]

    fig, ax = plt.subplots(figsize=(10, 4.5))
    for c in counters:
        pts = [(r["time"], r["est_wait"]) for r in rows if r["counter"] == c.name]
        line, = ax.plot([p[0] for p in pts], [p[1] for p in pts], label=c.name)
        ax.axhline(c.max_wait, color=line.get_color(), linestyle=":", linewidth=0.8)
    ticks = sorted({r["time"] for r in rows})[5::6]
    ax.set_xticks(ticks)
    ax.set_xlabel("Time of day")
    ax.set_ylabel("Estimated wait (minutes)")
    ax.set_title("Estimated waiting time per counter (dotted = allowed limit)")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig("output/wait_time_chart.png", dpi=150)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 4.5))
    width = 0.8 / len(names)
    for i, n in enumerate(names):
        hourly, _ = flag_peak_hours(rows, n)
        hours = list(range(10, 20))
        ax.bar([h + i * width for h in hours], [hourly.get(h, 0) for h in hours],
               width, label=n)
    ax.set_xticks([h + 0.4 for h in range(10, 20)])
    ax.set_xticklabels([f"{h}:00" for h in range(10, 20)])
    ax.set_ylabel("People arriving")
    ax.set_title("Hourly arrivals per counter")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig("output/hourly_arrivals_chart.png", dpi=150)
    plt.close(fig)
    return ["output/wait_time_chart.png", "output/hourly_arrivals_chart.png"]


# ----------------------------------------------------------------------------
# 5. USER INTERFACE
# ----------------------------------------------------------------------------
def get_int(prompt, low, high):
    """Keep asking until the user enters an integer within [low, high]."""
    while True:
        text = input(prompt).strip()
        digits = text[1:] if text[:1] == "-" else text      # allow a leading minus sign
        if not digits.isdigit():
            print("  Please enter a whole number.")
            continue
        value = int(text)
        if low <= value <= high:
            break
        print(f"  Value must be between {low} and {high}.")
    return value


def get_time(prompt):
    """Ask for HH:MM inside fest hours (10:00 - 20:00)."""
    while True:
        text = input(prompt).strip()
        if len(text) == 5 and text[2] == ":" and text[:2].isdigit() and text[3:].isdigit():
            if OPEN_MIN <= text_to_minute(text) <= CLOSE_MIN and int(text[3:]) < 60:
                break
        print("  Use HH:MM between 10:00 and 20:00 (example 13:30).")
    return text


def find_counter(counters, text):
    """Find a counter by list number ('2') or by part of its name ('food')."""
    text = text.strip().lower()
    if text.isdigit():
        number = int(text)
        return counters[number - 1] if 1 <= number <= len(counters) else None
    found = None
    if text:
        for c in counters:
            if text in c.name.lower():
                found = c
                break                   # first match is enough
    return found


def choose_counter(counters):
    for i, c in enumerate(counters, 1):
        print(f"  {i}. {c.describe()}")
    while True:
        c = find_counter(counters, input("Counter number or name: "))
        if c is not None:
            return c
        print("  No such counter. Type its number or part of its name.")


def send_alert(message):
    """Placeholder for a later phase: send the alert to volunteers by SMS / WhatsApp."""
    pass


def show_dashboard(rows, counters):
    """Counters ranked from most to least congested (wait / limit)."""
    summary = summarise_counters(rows, counters)
    ranked = sorted(summary.items(), key=lambda p: p[1]["max_wait"] / p[1]["limit"], reverse=True)
    print(f"\n{'Rank':<5}{'Counter':<20}{'Avg wait':>9}{'Max wait':>9}{'Limit':>7}{'First over':>12}  Status")
    for rank, (name, s) in enumerate(ranked, 1):
        status = classify(s["avg_wait"], s["max_wait"], s["limit"])
        print(f"{rank:<5}{name:<20}{s['avg_wait']:>9.1f}{s['max_wait']:>9.1f}{s['limit']:>7.0f}"
              f"{s['first_breach'] or '-':>12}  {status}")


def show_peaks(rows, counters):
    for c in counters:
        hourly, peaks = flag_peak_hours(rows, c.name)
        print(f"\n{c.name}")
        for h, v in hourly.items():
            print(f"  {h:02d}:00  {v:>4} {'#' * (v // 10)}{'  <-- PEAK' if h in peaks else ''}")
    pairs = shared_peaks(summarise_counters(rows, counters))
    print()
    if pairs:
        for a, b, hours in pairs:
            print(f"Peak together: {a} + {b} at {', '.join(f'{h:02d}:00' for h in hours)}")
    else:
        print("No two counters share a peak hour - staff can be shifted between them.")


def what_if(seed):
    """Re-run the same fest day with the recommended extra staff and compare (zip)."""
    before_counters = load_counters()
    before_rows = run_simulation(before_counters, seed, save=False)
    extra = recommended_extra(before_rows, before_counters)
    after_counters = load_counters()
    for c in after_counters:
        c.set_servers(c.servers + extra.get(c.name, 0))
    after_rows = run_simulation(after_counters, seed, save=False)
    before = summarise_counters(before_rows, before_counters)
    after = summarise_counters(after_rows, after_counters)
    print(f"\n{'Counter':<20}{'+Staff':>7}{'Max wait':>18}{'Minutes over limit':>22}")
    for name, b, a in zip(before, before.values(), after.values()):
        print(f"{name:<20}{extra.get(name, 0):>7}{b['max_wait']:>9.1f} ->{a['max_wait']:>5.1f}"
              f"{b['breaches'] * LOG_EVERY:>13} ->{a['breaches'] * LOG_EVERY:>4}")


def main():
    counters = load_counters()
    if not counters:
        print("No valid counters found. Check data/counters.csv")
        return
    print("=== CrowdWise - Fest Crowd & Queue Analyzer ===")
    while True:
        print("\n1. Run fest simulation\n2. Log a manual entry\n3. Counter ranking dashboard"
              "\n4. Peak-hour analysis\n5. Staff recommendations"
              "\n6. Generate report + charts\n7. What-if: apply recommended staff\n8. Exit")
        choice = get_int("Choose option (1-8): ", 1, 8)
        if choice == 8:
            print("Goodbye!")
            break
        if choice == 1:
            seed = get_int("Random seed (0 = different result every run): ", 0, 99999)
            run_simulation(counters, seed or None)
            print(f"Simulation complete. {len(load_log())} log rows saved to {LOG_FILE}.")
            continue
        if choice == 2:
            c = choose_counter(counters)
            t = get_time("Time (HH:MM): ")
            arrivals = get_int("People who arrived in last 10 min: ", 0, 5000)
            q = get_int("People currently in the queue: ", 0, 5000)
            row = log_manual_entry(c, t, arrivals, q, c.rate)
            print(f"Saved. Estimated wait at {c.name}: {row['est_wait']} min.")
            continue
        if choice == 7:
            seed = get_int("Random seed (0 = random): ", 0, 99999) or random.randint(1, 99999)
            print(f"Same day simulated twice with seed {seed}: current staff vs recommended staff.")
            what_if(seed)
            continue
        rows = load_log()
        if not rows:
            print("No data yet - run the simulation (option 1) first.")
            continue
        if choice == 3:
            show_dashboard(rows, counters)
        elif choice == 4:
            show_peaks(rows, counters)
        elif choice == 5:
            print()
            for s in generate_suggestions(rows, counters):
                print(" *", s)
                if s.startswith("[CRITICAL]"):
                    send_alert(s)          # does nothing yet (placeholder)
        elif choice == 6:
            path = write_report(rows, counters)
            charts = draw_charts(rows, counters)
            print(f"Report saved to {path}\nCharts saved: {', '.join(charts)}")


if __name__ == "__main__":
    main()
