import json, os, sqlite3, tempfile, threading, unittest, urllib.request, urllib.error
os.environ["SEATING_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
import app
from http.server import ThreadingHTTPServer

app.Handler.log_message = lambda *a, **k: None   # keep test output clean
USNS = ["4MH24CA%03d" % n for n in range(21, 33)]            # 12 sample students
ROOMS = [{"name": "Room 101", "capacity": 7}, {"name": "Room 102", "capacity": 7}]


def call(method, path, body=None):
    req = urllib.request.Request("http://127.0.0.1:8099" + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.init_db()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 8099), app.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_sequential_allocation(self):
        code, d = call("POST", "/api/allocate", {"usns": USNS, "rooms": ROOMS})
        self.assertEqual(code, 200)
        self.assertEqual(d["rooms"][0]["seats"][0], {"seat": 1, "usn": "4MH24CA021"})
        self.assertEqual(d["rooms"][0]["seats"][6], {"seat": 7, "usn": "4MH24CA027"})
        self.assertEqual(d["rooms"][1]["seats"][0], {"seat": 1, "usn": "4MH24CA028"})

    def test_room_wise_counts(self):
        _, d = call("POST", "/api/allocate", {"usns": USNS, "rooms": ROOMS})
        self.assertEqual([r["occupied"] for r in d["rooms"]], [7, 5])
        self.assertEqual(d["vacant"], 2)

    def test_allocation_persisted(self):
        call("POST", "/api/allocate", {"usns": USNS, "rooms": ROOMS})
        code, d = call("GET", "/api/allocation")
        self.assertEqual(code, 200)
        self.assertEqual(sum(r["occupied"] for r in d["rooms"]), 12)

    def test_insufficient_capacity(self):
        rooms = [{"name": "A", "capacity": 5}, {"name": "B", "capacity": 5}]
        code, d = call("POST", "/api/allocate", {"usns": USNS, "rooms": rooms})
        self.assertEqual(code, 400)
        self.assertIn("Insufficient seating capacity", d["error"])

    def test_invalid_usn(self):
        code, _ = call("POST", "/api/allocate", {"usns": ["ABC123"] + USNS[:3], "rooms": ROOMS})
        self.assertEqual(code, 400)

    def test_duplicate_usn(self):
        code, d = call("POST", "/api/allocate", {"usns": USNS[:3] + [USNS[0]], "rooms": ROOMS})
        self.assertEqual(code, 400)
        self.assertIn("Duplicate USN", d["error"])

    def test_invalid_capacity(self):
        code, _ = call("POST", "/api/allocate", {"usns": USNS, "rooms": [{"name": "A", "capacity": 0}]})
        self.assertEqual(code, 400)

    def test_db_seat_constraint(self):
        call("POST", "/api/allocate", {"usns": USNS, "rooms": ROOMS})
        with self.assertRaises(sqlite3.IntegrityError):
            with app.db() as c:
                c.execute("INSERT INTO allocation VALUES ('4MH24CA099','Room 101',1)")


if __name__ == "__main__":
    unittest.main()
