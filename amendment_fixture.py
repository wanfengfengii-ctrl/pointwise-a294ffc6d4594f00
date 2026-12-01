"""Reusable HTTP input and ordinary-order regression for the classroom retrial."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from demo import REQUIREMENTS, RunningServer, _call, _expect, load_sample
from issue.server import StaffHandler, initialize_staff, serve_staff
from press.server import serve_desk
from service import ClassroomHTTPServer


def pair(a, b):
    return [{"desk": "A", "option_id": a}, {"desk": "B", "option_id": b}]


def issue_example(staff, tag="retrial"):
    proof = load_sample()
    proof["strips"]["A"]["options"].append({"id": "spare", "category": "reinforced", "mm": 7})
    edition = _call(staff, "POST", "/editions", proof)
    _call(staff, "POST", "/sessions", {"session_id": tag, "name": "装裱复试"})
    _call(staff, "POST", f"/sessions/{tag}/desks", {"A": "甲桌", "B": "乙桌"})
    _call(staff, "POST", f"/sessions/{tag}/exercises", {
        "exercise_id": tag, "edition_id": edition["edition_id"], "requirements": REQUIREMENTS,
    })
    order = _call(staff, "POST", "/orders", {"request_id": tag, "exercise_id": tag})
    proposal = {
        "request_id": f"change-{tag}", "order_id": order["order_id"],
        "trials": [pair("left", "right"), pair("spare", "right")],
        "options": ["left", "spare"],
    }
    return order, proposal


def verify(root):
    staff_db = root / "staff.sqlite"
    with RunningServer(serve_staff(staff_db, 0)) as staff:
        order, proposal = issue_example(staff)
    order_id = order["order_id"]
    grants = {desk: copy["body"]["allowed"] for desk, copy in order["copies"].items()}
    _expect(grants, {"A": ["left", "right"], "B": ["right"]})

    tickets = {}
    for desk in ("A", "B"):
        path = root / f"{desk}.sqlite"
        with RunningServer(serve_desk(path, desk)) as bench:
            _call(bench, "POST", "/intakes", {"desk": desk, "copy": order["copies"][desk]})
            view = _call(bench, "GET", f"/options/{order_id}")
            _expect([item["id"] for item in view["options"]], grants[desk])
            _expect(view["placement"], None)
            request = {"order_id": order_id, "option_id": "right", "submission_id": f"press-{desk}"}
            if desk == "A":
                error = _call(bench, "POST", "/placements", {**request, "option_id": "spare"}, 403)
                _expect(error["error"], "choice_not_authorized")
            tickets[desk] = _call(bench, "POST", "/placements", request)
        with RunningServer(serve_desk(path, desk)) as bench:
            _expect(_call(bench, "POST", "/placements", request), tickets[desk])

    with RunningServer(serve_staff(staff_db, 0)) as staff:
        first = _call(staff, "POST", "/finish", {"order_id": order_id, "tickets": [tickets["B"]]})
        _expect(first["missing"], ["A"])
        finished = _call(staff, "POST", "/finish", {"order_id": order_id, "tickets": [tickets["A"]]})
    with RunningServer(serve_staff(staff_db, 0)) as staff:
        _expect(_call(staff, "GET", "/finished/" + finished["frame_id"]), finished)
    _expect(finished["tickets"], tickets)
    actual = {desk: ticket["body"]["option"]["id"] for desk, ticket in tickets.items()}
    _expect(actual, {"A": "right", "B": "right"})
    print(json.dumps({"proposal_input": proposal, "original_grants": grants,
                      "ordinary_placements": actual, "ordinary_frame": finished["frame_id"]},
                     ensure_ascii=False, sort_keys=True))


class StaffPreview(StaffHandler):
    def get(self, connection, parts, body):
        if parts == ("health",):
            return {"status": "ready"}
        return super().get(connection, parts, body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("verify")
    serve = sub.add_parser("serve")
    serve.add_argument("--host", choices=["127.0.0.1"], required=True)
    serve.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="classroom-retrial-") as directory:
        root = Path(directory)
        if args.command == "verify":
            verify(root)
        else:
            database = root / "staff.sqlite"
            initialize_staff(database)
            with ClassroomHTTPServer(database, args.port, StaffPreview) as server:
                server.serve_forever()


if __name__ == "__main__":
    main()
