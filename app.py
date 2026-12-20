"""Cloud-Based Examination Seating Arrangement - Python 3 standard library only."""
import json, os, re, sqlite3, sys, threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("SEATING_DB", os.path.join(BASE, "data", "seating.db"))
USN_RE = re.compile(r"^\d[A-Z]{2}\d{2}[A-Z]{2}\d{3}$")   # e.g. 4MH24CA028
LOCK = threading.Lock()


def db():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS rooms (
            room_name TEXT PRIMARY KEY,
            capacity  INTEGER NOT NULL CHECK (capacity > 0),
            position  INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS allocation (
            usn       TEXT PRIMARY KEY,
            room_name TEXT NOT NULL REFERENCES rooms(room_name),
            seat_no   INTEGER NOT NULL CHECK (seat_no > 0),
            UNIQUE (room_name, seat_no)
        );""")


def validate(body):
    usns = [u.strip().upper() for u in body.get("usns", []) if str(u).strip()]
    rooms = body.get("rooms", [])
    if not usns:
        return None, None, "Enter at least one USN."
    bad = [u for u in usns if not USN_RE.match(u)]
    if bad:
        return None, None, "Invalid USN format: " + ", ".join(bad[:3])
    dup = sorted({u for u in usns if usns.count(u) > 1})
    if dup:
        return None, None, "Duplicate USN: " + ", ".join(dup)
    if not rooms or len(rooms) > 10:
        return None, None, "Provide between 1 and 10 rooms."
    clean, names = [], set()
    for r in rooms:
        name = str(r.get("name", "")).strip()
        try:
            cap = int(r.get("capacity"))
        except (TypeError, ValueError):
            return None, None, "Room capacity must be a whole number."
        if not name or cap < 1 or cap > 500:
            return None, None, "Each room needs a name and a capacity from 1 to 500."
        if name in names:
            return None, None, "Duplicate room name: " + name
        names.add(name)
        clean.append((name, cap))
    total = sum(c for _, c in clean)
    if len(usns) > total:
        return None, None, "Insufficient seating capacity: %d students but only %d seats." % (len(usns), total)
    return usns, clean, None


def allocate(usns, rooms):
    """Assign seats sequentially: fill Room 1 from seat 1, then continue in Room 2, ..."""
    result, i = [], 0
    for name, cap in rooms:
        seats = []
        for seat in range(1, cap + 1):
            seats.append({"seat": seat, "usn": usns[i] if i < len(usns) else None})
            i += 1
        result.append({"room": name, "capacity": cap,
                       "occupied": sum(1 for s in seats if s["usn"]), "seats": seats})
    return result


def save(result):
    with LOCK, db() as c:
        c.execute("DELETE FROM allocation")
        c.execute("DELETE FROM rooms")
        for pos, r in enumerate(result):
            c.execute("INSERT INTO rooms VALUES (?,?,?)", (r["room"], r["capacity"], pos))
            for s in r["seats"]:
                if s["usn"]:
                    c.execute("INSERT INTO allocation VALUES (?,?,?)", (s["usn"], r["room"], s["seat"]))


def load():
    with db() as c:
        rooms = c.execute("SELECT * FROM rooms ORDER BY position").fetchall()
        out = []
        for r in rooms:
            rows = c.execute("SELECT usn, seat_no FROM allocation WHERE room_name=?", (r["room_name"],)).fetchall()
            by = {x["seat_no"]: x["usn"] for x in rows}
            seats = [{"seat": n, "usn": by.get(n)} for n in range(1, r["capacity"] + 1)]
            out.append({"room": r["room_name"], "capacity": r["capacity"], "occupied": len(rows), "seats": seats})
        return out


class Handler(BaseHTTPRequestHandler):
    def send(self, code, obj, ctype="application/json"):
        data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            with open(os.path.join(BASE, "static", "index.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if self.path == "/api/allocation":
            return self.send(200, {"rooms": load()})
        return self.send(404, {"error": "Not found"})

    def do_POST(self):
        if self.path != "/api/allocate":
            return self.send(404, {"error": "Not found"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except ValueError:
            return self.send(400, {"error": "Request body must be valid JSON."})
        usns, rooms, err = validate(body)
        if err:
            return self.send(400, {"error": err})
        result = allocate(usns, rooms)
        save(result)
        return self.send(200, {"students": len(usns), "seats": sum(c for _, c in rooms),
                               "vacant": sum(c for _, c in rooms) - len(usns), "rooms": result})

    def log_message(self, fmt, *args):
        sys.stdout.write("%s - %s\n" % (self.address_string(), fmt % args))


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    init_db()
    print("Exam Seating Arrangement server")
    print("Database initialised: %s" % os.path.relpath(DB_PATH, BASE))
    print("Listening on http://0.0.0.0:%d  (Ctrl+C to stop)" % port, flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
