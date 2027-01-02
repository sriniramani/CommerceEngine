"""The SafeOTC web platform through its HTTP API."""

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from safeotc.api import create_app
from safeotc.config import Settings
from safeotc.login import hash_password

BASE = "http://127.0.0.1:8000"
CONTACT = {
    "name": "Mike Smith",
    "birth_date": "1976-03-04",
    "member_id": "HS1234567",
    "address": "12 Hangar Road, Fresno CA",
    "state": "CA",
}
PILOT = {
    "age_group": "18_to_64",
    "allergies": ["aspirin"],
    "problem": "cut finger and back pain",
    "medications": "lisinopril",
    "is_pilot": True,
    "self_check": [False] * 6,
    "allowance": 10,
}


@pytest.fixture
def settings(tmp_path):
    return Settings(
        env="dev", data_dir=tmp_path, public_url=BASE, kms="local", kms_key="", app_secret="",
        reviewer_key="reviewer-key", admin_key="admin-key", a2a_key="a2a-key", cors=(),
        rate_per_minute=10_000, tax_rate=None,
        login_user="", login_hash="", simulate_flag=False,
    )  # fmt: skip


@pytest.fixture
def client(settings):
    app = create_app(settings)
    with TestClient(app) as c:
        yield c
    app.state.service.store.close()


class Member:
    def __init__(self, client, **intake):
        self.client = client
        made = client.post("/api/session", json={"accepted": True, "version": "2026-01"}).json()
        self.headers = {"Authorization": f"Bearer {made['token']}"}
        self.ok("PUT", "/api/session/intake", {**PILOT, **intake})

    def call(self, method, path, body=None):
        return self.client.request(method, path, json=body, headers=self.headers)

    def ok(self, method, path, body=None):
        response = self.call(method, path, body)
        assert response.status_code == 200, response.text
        return response.json()

    def cart(self, **items):
        return self.ok("PUT", "/api/session/cart", {"items": {k[1:]: v for k, v in items.items()}})

    def pay(self, contact=CONTACT, **extra):
        body = {"confirmation": "COMPLETE TRANSACTION", "contact": contact, **extra}
        for kind in ("flex", "card"):
            token = self.ok("POST", f"/api/payment-token/{kind}")["token"]
            body.setdefault(f"{kind}_token", token)
        body.setdefault("reviewed", self.ok("GET", "/api/session/check")["reviewed"])
        return self.call("POST", "/api/session/checkout", body)


def test_pilot_order_from_start_to_finish(client, settings):
    mike = Member(client)
    assert mike.cart(_1344=1, _1332=1, _1001=1)["report"]["verdict"] == "BLOCK"
    checked = mike.cart(_1344=1, _1332=1)
    assert checked["report"]["verdict"] == "NEEDS_CLINICIAN"
    assert (checked["quote"]["flex_cents"], checked["quote"]["card_cents"]) == (1000, 400)

    assert mike.pay().status_code == 409  # not approved yet
    request = mike.ok("POST", "/api/session/approval")
    assert set(request["reasons"]) == {"AME"}
    assert "Mike" not in str(request) and "HS1234567" not in str(request)
    approve = {"role": "AME", "approve": True, "reviewer": "Demo"}
    assert mike.ok("POST", "/api/simulate/clinician", approve)["status"] == "APPROVED"

    done = mike.pay()
    assert done.status_code == 200, done.text
    order = done.json()["order"]
    assert order["subtotal"] == "$14.00"
    assert order["member_id_masked"] == "•••• 4567"
    assert "Hangar" not in done.text
    assert mike.pay().status_code == 409  # one checkout per session

    link = done.json()["card"]["image"].removeprefix(BASE)
    assert client.get(link).content.startswith(b"\x89PNG")
    assert client.get(re.sub("signature=.", "signature=!", link)).status_code == 403

    trace = mike.ok("GET", "/api/session/trace")
    assert trace["audit"]["intact"]
    assert "lisinopril" not in str(trace) and "Mike" not in str(trace)
    stored = b"".join(p.read_bytes() for p in settings.data_dir.glob("safeotc.db*"))
    for secret in (b"Mike Smith", b"HS1234567", b"Hangar", b"lisinopril"):
        assert secret not in stored


def test_changing_the_cart_cancels_an_approval(client):
    mike = Member(client)
    mike.cart(_1332=1)
    mike.ok("POST", "/api/session/approval")
    mike.ok("POST", "/api/simulate/clinician", {"role": "AME", "approve": True, "reviewer": "Demo"})
    mike.cart(_1332=2)
    assert mike.pay().status_code == 409


def test_second_order_in_a_quarter_is_refused(client):
    first, second = Member(client), Member(client)
    for member in (first, second):
        member.cart(_1344=1)
    assert first.pay().status_code == 200
    refused = second.pay()
    assert refused.status_code == 409 and "one delivery order a quarter" in refused.text


def test_blocked_items_cannot_be_approved_or_bought(client):
    mike = Member(client)
    assert mike.cart(_1095=1)["report"]["verdict"] == "BLOCK"
    assert mike.call("POST", "/api/session/approval").status_code == 409
    assert mike.pay().status_code == 409


def test_a_minor_cannot_buy_dextromethorphan_in_california(client):
    teen = Member(client, age_group="under_18", is_pilot=False, self_check=[])
    assert teen.cart(_2514=1)["report"]["verdict"] == "BLOCK"
    # Claiming to be an adult doesn't help: the birth date must match.
    teen.ok("PUT", "/api/session/intake", {**PILOT, "is_pilot": False, "self_check": []})
    teen.cart(_2514=1)
    born = date(date.today().year - 16, 1, 1).isoformat()
    refused = teen.pay({**CONTACT, "birth_date": born})
    assert refused.status_code == 409 and "date of birth" in refused.text


def test_california_warning_is_on_the_product(client):
    member = Member(client, allergies=[])
    found = member.ok("GET", "/api/recommendations?q=aspirin")
    aspirin = next(p for p in found if p["item_number"] == "1095")
    assert "State of California" in aspirin["warning"]
    member.ok("PUT", "/api/session/intake", {**PILOT, "allergies": [], "in_california": False})
    found = member.ok("GET", "/api/recommendations?q=aspirin")
    assert all(p["warning"] == "" for p in found)


def test_payment_token_kind_is_enforced(client):
    mike = Member(client)
    mike.cart(_1344=1)
    card = mike.ok("POST", "/api/payment-token/card")["token"]
    assert mike.pay(flex_token=card).status_code == 400
    assert mike.pay(flex_token="tok_flex_made_up").status_code == 400


def test_chat_cannot_skip_checkout(client):
    mike = Member(client)
    mike.cart(_1344=1)
    answer = mike.ok("POST", "/api/session/chat", {"text": "COMPLETE TRANSACTION"})
    assert answer["session"]["order"] is None


@pytest.mark.parametrize(
    ("path", "header"),
    [
        ("/api/admin/dashboard", "X-Admin-Key"),
        ("/api/admin/events", "X-Admin-Key"),
        ("/api/studio", "X-Admin-Key"),
        ("/api/review", "X-Reviewer-Key"),
    ],
)
def test_staff_routes_need_a_key(client, path, header):
    assert client.get(path).status_code == 401
    assert client.get(path, headers={header: "wrong"}).status_code == 401
    assert client.get(path, headers={header: "wröng".encode()}).status_code == 401


def test_empty_keys_never_work(settings, tmp_path):
    app = create_app(replace(settings, admin_key="", data_dir=tmp_path / "b"))
    with TestClient(app) as c:
        assert c.get("/api/admin/dashboard", headers={"X-Admin-Key": ""}).status_code == 401
    app.state.service.store.close()


def test_studio_makes_a_reviewed_california_edition(client):
    key = {"X-Admin-Key": "admin-key"}
    options = client.get("/api/studio", headers=key).json()
    made = client.post("/api/studio/editions", json=options["presets"][0], headers=key).json()
    assert made["approved"] and "California edition" in made["html"]
    # A person has to release it. Until then there is no download.
    assert made["status"] == "HELD" and "pdf" not in made
    decision = f"/api/studio/editions/{made['trace_id']}/decision"
    yes = {"release": True, "reviewer": "Pat Lee"}
    assert client.post(decision, json=yes).status_code == 401
    released = client.post(decision, json=yes, headers=key).json()
    assert client.get(released["file"].removeprefix(BASE)).content.startswith(b"%PDF")
    assert client.post(decision, json=yes, headers=key).status_code == 409
    again = client.post("/api/studio/editions", json=options["presets"][0], headers=key).json()
    decision = f"/api/studio/editions/{again['trace_id']}/decision"
    unsaid = client.post(decision, json={"reviewer": "Pat Lee"}, headers=key).json()
    assert unsaid == {"status": "RETURNED", "file": ""}  # no answer never means yes
    events = client.get("/api/admin/events?session_id=studio", headers=key).json()
    assert [e["event"] for e in events] == [
        "edition_planned", "edition_reviewed", "edition_rendered", "edition_decided",
    ] * 2  # fmt: skip
    odd = {"name": "Anyone", "needs": ["pain"], "avoid": ["gluten"]}
    assert client.post("/api/studio/editions", json=odd, headers=key).status_code == 400


def test_the_log_keeps_file_fingerprints_whole(client):
    store = client.app.state.service.store
    digits = "a" * 40 + "5551234567" + "b" * 14
    kept = store.scrub("studio", {"sha256": digits, "note": "call 555-123-4567"})
    assert kept["sha256"] == digits and "4567" not in kept["note"]


def test_commerce_kit_is_held_for_a_person(client):
    key = {"X-Admin-Key": "admin-key"}
    body = {"items": ["1344", "1095"]}
    assert client.post("/api/studio/kits", json=body).status_code == 401
    made = client.post("/api/studio/kits", json=body, headers=key).json()
    assert made["status"] == "HELD" and not made["problems"] and "file" not in made
    assert all(c["ready"] == 0 and c["missing"] for c in made["channels"])
    aspirin = made["pages"][1]["html"]
    assert "WARNING:" in aspirin and "data:image/jpeg" in aspirin and "../" not in aspirin
    decision = f"/api/studio/editions/{made['trace_id']}/decision"
    released = client.post(decision, json={"release": True, "reviewer": "Pat Lee"}, headers=key)
    data = client.get(released.json()["file"].removeprefix(BASE)).content
    assert "channels/amazon.json" in ZipFile(BytesIO(data)).namelist()
    events = client.get("/api/admin/events?session_id=studio", headers=key).json()
    assert [e["event"] for e in events] == [
        "market_read", "search_content_written", "sales_copy_written", "channels_drafted",
        "kit_reviewed", "edition_decided",
    ]  # fmt: skip
    mock = client.post("/api/studio/kits", json={**body, "demo_data": True}, headers=key).json()
    assert mock["status"] == "HELD" and all(c["ready"] == 0 for c in mock["channels"])
    assert all(len(c["missing"]) == 1 for c in mock["channels"])  # only the real values
    assert mock["market"]["1095"]["simulated"] and len(mock["market"]["1095"]["competitors"]) == 3
    for bad in (["9999"], ["12"], [], ["<b>"]):
        reply = client.post("/api/studio/kits", json={"items": bad}, headers=key)
        assert reply.status_code in (400, 422)


def test_sessions_need_a_valid_token(client):
    assert client.get("/api/session").status_code == 401
    bad = {"Authorization": "Bearer guess"}
    assert client.get("/api/session", headers=bad).status_code == 401


def test_simulation_is_off_outside_development(settings, tmp_path, monkeypatch):
    with pytest.raises(RuntimeError):  # local keys are for development only
        create_app(replace(settings, env="prod", data_dir=tmp_path / "p"))


def test_rate_limit_and_headers(settings, tmp_path):
    app = create_app(replace(settings, rate_per_minute=3, data_dir=tmp_path / "r"))
    with TestClient(app) as c:
        codes = [c.get("/api/about").status_code for _ in range(4)]
        assert codes == [200, 200, 200, 429]
        headers = c.get("/healthz").headers
        assert "max-age" in headers["strict-transport-security"]
        assert "script-src 'self'" in headers["content-security-policy"]
    app.state.service.store.close()


def test_large_bodies_are_refused(client):
    assert client.post("/api/session", content=b"x" * 70_000).status_code == 413


def test_audit_log_cannot_be_edited_quietly(client):
    Member(client)
    store = client.app.state.service.store
    with pytest.raises(Exception, match="append-only"), store.write() as db:
        db.execute("UPDATE audit SET verdict = 'PASS'")
    with store.write() as db:  # someone with full database access removes the guard
        db.execute("DROP TRIGGER audit_no_update")
        db.execute("UPDATE audit SET event = 'nothing' WHERE seq = 2")
    assert store.verify_audit() == {"intact": False, "events": 1, "broken_at": 2}


def test_sealed_data_is_bound_to_its_record(client):
    crypto = client.app.state.service.crypto
    sealed = crypto.seal({"a": 1}, "session:one")
    assert crypto.open(sealed, "session:one") == {"a": 1}
    with pytest.raises(Exception):  # noqa: B017  (any failure is right, returning data is not)
        crypto.open(sealed, "session:two")


def test_agent_endpoint(client):
    card = client.get("/.well-known/agent-card.json").json()
    assert card["supportedInterfaces"][0]["protocolVersion"] == "1.0"

    def send(data, key="a2a-key"):
        body = {
            "jsonrpc": "2.0", "id": 1, "method": "SendMessage",
            "params": {"message": {"messageId": "m", "role": "ROLE_USER",
                                   "parts": [{"data": data}]}},
        }  # fmt: skip
        return client.post("/a2a", json=body, headers={"X-A2A-Key": key})

    ask = {"cart": {"1332": 1}, "is_pilot": True, "age_group": "18_to_64", "allergies": [],
           "medications": [], "conditions": []}  # fmt: skip
    assert send({}, "wrong").status_code == 401
    task = send(ask).json()["result"]["task"]
    assert task["status"]["state"] == "TASK_STATE_COMPLETED"
    assert task["artifacts"][0]["parts"][0]["data"]["verdict"] == "NEEDS_CLINICIAN"
    assert "error" in send({**ask, "name": "Mike Smith"}).json()
    assert "error" in send({**ask, "conditions": ["bad knee"]}).json()
    assert "error" in send({**ask, "allergy_classes": ["everything"]}).json()
    for field in ask:  # a missing answer must never look like a clean result
        partial = {k: v for k, v in ask.items() if k != field}
        assert field in send(partial).json()["error"]["message"]

    def verdict(**change):
        advil = {**ask, "cart": {"2050": 1}, "is_pilot": False, **change}
        task = send(advil).json()["result"]["task"]
        return task["artifacts"][0]["parts"][0]["data"]["verdict"]

    assert verdict() == "PASS"
    assert verdict(allergies=["Ibuprofen"]) == verdict(allergies=["Advil"]) == "BLOCK"
    assert verdict(allergy_classes=["NSAID"]) == "BLOCK"
    assert verdict(conditions=["Bleeding Disorder"]) == "NEEDS_CLINICIAN"
    assert verdict(medications=["omeprazole/Eliquis"]) == "NEEDS_CLINICIAN"


def test_swaps_solve_the_problem_they_are_offered_for(client):
    mike = Member(client, medications="none")
    cart = mike.cart(_1332=1, _1344=1)["cart"]
    grounded = next(p for p in cart if p["item_number"] == "1332")
    assert [s["item_number"] for s in grounded["swaps"]] == ["1105", "1001"]
    assert next(p for p in cart if p["item_number"] == "1344")["swaps"] == []
    after = mike.cart(_1105=1, _1344=1)
    assert after["report"]["verdict"] == "PASS"
    # Acetaminophen is already in the cart, so it isn't offered a second time.
    cart = mike.cart(_1332=1, _1001=1)["cart"]
    assert not any("acetaminophen" in s["ingredients"] for p in cart for s in p["swaps"])


def test_site_sign_in(settings, tmp_path):
    app = create_app(
        replace(settings, login_user="demo", login_hash=hash_password("right one"),
                data_dir=tmp_path / "l")
    )  # fmt: skip
    with TestClient(app, follow_redirects=False) as c:
        assert c.get("/").headers["location"] == "/login"
        for path in ("/api/about", "/product-images/1344.jpg", "/files/x", "/assets/x"):
            assert c.get(path).status_code == 401
        assert c.get("/healthz").status_code == 200
        assert c.post("/login", data={"user": "demo", "password": "wrong"}).status_code == 401
        assert c.post("/login", data={"user": "who", "password": "right one"}).status_code == 401
        c.cookies.set("safeotc_login", "9999999999.forged")
        assert c.get("/api/about").status_code == 401
        c.cookies.clear()
        done = c.post("/login", data={"user": "demo", "password": "right one"})
        cookie = done.headers["set-cookie"].lower()
        assert done.status_code == 303 and "httponly" in cookie and "samesite=strict" in cookie
        assert c.get("/api/about").status_code == 200
        codes = [c.post("/login", data={"user": "demo", "password": "x"}).status_code
                 for _ in range(9)]  # fmt: skip
        assert codes[-1] == 429
    app.state.service.store.close()


def test_sign_in_never_works_when_it_is_not_set_up(client):
    assert client.post("/login", data={"user": "", "password": ""}).status_code == 401


def test_simultaneous_requests_never_lose_an_answer(client):
    member = Member(client, allergies=[], is_pilot=False, self_check=[])
    member.cart(_2050=1)
    told = {**PILOT, "allergies": ["ibuprofen"], "is_pilot": False, "self_check": []}
    with ThreadPoolExecutor(8) as pool:
        for _ in range(6):
            member.ok("PUT", "/api/session/intake", {**told, "allergies": []})
            jobs = [pool.submit(member.call, "GET", "/api/session/check") for _ in range(3)]
            jobs += [pool.submit(member.call, "POST", "/api/payment-token/card") for _ in range(3)]
            saved = pool.submit(member.call, "PUT", "/api/session/intake", told)
            assert all(j.result().status_code == 200 for j in [*jobs, saved])
            assert member.ok("GET", "/api/session")["allergies"] == ["ibuprofen"]
            assert member.ok("GET", "/api/session/check")["report"]["verdict"] == "BLOCK"


def test_a_remark_in_chat_cannot_turn_off_the_pilot_checks(client):
    mike = Member(client)
    mike.cart(_1927=1)
    for text in ("what can my passenger take for nausea?", "I'm a passenger"):
        chat = mike.ok("POST", "/api/session/chat", {"text": text})
        assert "won't show" not in chat["answer"]
        assert mike.ok("GET", "/api/session/check")["report"]["verdict"] == "NEEDS_CLINICIAN"
    assert "pilot checks stay on" in chat["answer"]


def test_saving_the_questions_keeps_what_chat_learned(client):
    member = Member(client, is_pilot=False, self_check=[], allergies=[])
    member.cart(_2050=1)
    session = member.ok("POST", "/api/session/chat", {"text": "I have a bleeding disorder"})
    assert session["session"]["intake"]["conditions"] == ["bleeding disorder"]
    member.ok("PUT", "/api/session/intake", session["session"]["intake"])
    assert member.ok("GET", "/api/session/check")["report"]["verdict"] == "NEEDS_CLINICIAN"


def test_medicines_we_do_not_know_are_never_ignored(client):
    member = Member(client, is_pilot=False, self_check=[], allergies=[], medications="Zoloft")
    checked = member.cart(_2050=1)
    notes = str([r["result"]["advice"] for r in checked["report"]["runs"]])
    assert "couldn't check this order against zoloft" in notes
    assert member.ok("GET", "/api/session")["unchecked"] == ["zoloft"]
    # "levothyroxine, a blood thinner" read as if the first were the second
    both = Member(
        client, is_pilot=False, self_check=[], allergies=[], medications="zoloft, xarelto"
    )
    notes = str([r["result"]["advice"] for r in both.cart(_2050=1)["report"]["runs"]])
    assert "zoloft or " in notes
    member.ok("PUT", "/api/session/intake", {**PILOT, "allergies": [], "medications": "zolpidem"})
    assert member.cart(_1001=1)["report"]["verdict"] == "NEEDS_CLINICIAN"
    assert member.cart(_1344=1)["report"]["verdict"] == "PASS"  # bandages need no AME
    assert "zolpidem" not in str(member.ok("GET", "/api/session/trace")).lower()


def test_california_rules_follow_the_delivery_address(client):
    member = Member(client, is_pilot=False, self_check=[], in_california=False)
    member.cart(_1344=1)
    for place in (
        {"address": "1 Main Street, Reno", "state": "CA"},
        {"address": "1 Main Street, Los Angeles, CA 90001", "state": "NV"},
        {"address": "1 Main Street, Los Angeles 90001", "state": "NV"},
    ):
        refused = member.pay({**CONTACT, **place})
        assert refused.status_code == 409 and "in California" in refused.text
    nevada = {"address": "90210 California Street, Reno 89501", "state": "NV"}
    assert member.pay({**CONTACT, **nevada}).status_code == 200


def test_personal_text_in_an_allergy_stays_out_of_the_packet(client):
    mike = Member(client, allergies=["sulfa", "latex", "jane doe", "x@example.com 555-867-5309"])
    mike.cart(_1332=1)
    seen = str(mike.ok("POST", "/api/session/approval")) + str(
        mike.ok("GET", "/api/session/trace")["sent_to_agents"]
    )
    assert "sulfa" in seen and "latex" in seen
    for secret in ("jane", "example.com", "867-5309"):
        assert secret not in seen
    # The member still reads their own words.
    assert "jane doe" in str(mike.ok("GET", "/api/session/check")["report"])


def test_only_the_order_that_was_reviewed_can_be_placed(client):
    member = Member(client, medications="none")
    old = member.cart(_1344=1)["reviewed"]
    member.ok("POST", "/api/session/chat", {"text": "add 2 of 1105"})
    refused = member.pay(reviewed=old)
    assert refused.status_code == 409 and "changed after you reviewed" in refused.text
    assert member.pay().status_code == 200


def test_a_decline_stands_after_changing_the_cart_and_back(client):
    member = Member(client, is_pilot=False, self_check=[], allergies=[], medications="aspirin")
    member.cart(_2050=1)
    member.ok("POST", "/api/session/approval")
    no = {"role": "MD", "approve": False, "reviewer": "Demo", "note": "Too risky for you"}
    member.ok("POST", "/api/simulate/clinician", no)
    assert "clinician" not in [o["kind"] for o in member.ok("GET", "/api/session/check")["options"]]
    member.cart(_1104=1)
    member.ok("POST", "/api/session/approval")
    member.cart(_2050=1)
    again = member.ok("POST", "/api/session/approval")
    assert again["status"] == "REJECTED"
    assert again["decisions"]["MD"]["note"] == "Too risky for you"


def test_the_safest_option_comes_first_and_a_person_decides(client):
    mike = Member(client, medications="none")
    checked = mike.cart(_1332=1, _1344=1)
    options = checked["options"]
    assert [o["kind"] for o in options] == ["swap", "remove", "clinician"]
    assert [o["default"] for o in options] == [True, False, False]
    assert checked["report"]["verdict"] == "NEEDS_CLINICIAN"  # nothing changed by itself
    after = mike.ok("POST", "/api/session/choice", {"kind": "swap"})
    assert after["report"]["verdict"] == "PASS" and after["options"] == []
    assert {p["item_number"] for p in after["cart"]} == {"1105", "1344"}
    chosen = [e for e in mike.ok("GET", "/api/session/trace")["events"]
              if e["event"] == "option_chosen"]  # fmt: skip
    assert chosen[0]["detail"]["was_default"] is True
    assert mike.call("POST", "/api/session/choice", {"kind": "swap"}).status_code == 409


def test_blocked_items_offer_no_clinician(client):
    mike = Member(client, medications="none")
    options = mike.cart(_1095=1)["options"]
    assert options and "clinician" not in [o["kind"] for o in options]
    assert options[0]["verdict"] == "PASS"


def test_starter_picks_are_safe_and_never_added_alone(client):
    mike = Member(client, medications="none")
    picks = mike.ok("GET", "/api/session/starter")
    assert [p["for"] for p in picks] == ["cut finger", "back pain"]
    assert mike.ok("GET", "/api/session")["cart"] == {}
    added = mike.cart(**{f"_{p['item_number']}": 1 for p in picks})
    assert added["report"]["verdict"] == "PASS"


def test_childrens_items_are_for_children(client):
    def first(member):
        return member.ok("GET", "/api/recommendations?q=acetaminophen chewable")[0]["item_number"]

    def chat(member):
        body = member.ok("POST", "/api/session/chat", {"text": "something for a headache"})
        return body["session"]["messages"][-1]["text"]

    adult = Member(client, medications="none", allergies=[], problem="headache", is_pilot=False)
    child = Member(client, medications="none", allergies=[], problem="headache", is_pilot=False,
                   age_group="under_18")  # fmt: skip
    assert first(child) == "1423" and first(adult) != "1423"
    assert "1423" not in [p["item_number"] for p in adult.ok("GET", "/api/session/starter")]
    assert "Shopping for a child?" in chat(adult) and "Shopping for a child?" not in chat(child)


def test_products_are_sorted_safest_first(client):
    mike = Member(client)
    found = mike.ok("GET", "/api/recommendations?q=pain")
    flagged = [bool(p["blocked"]) for p in found]
    assert flagged == sorted(flagged) and any(flagged)
    assert found[0]["safest"] and not any(p["safest"] for p in found[1:])


def test_odd_characters_are_refused_not_crashed_on(client):
    path = "/files/a.png?expires=9999999999&signature=%C3%A9"
    assert client.get(path).status_code == 403


def test_the_clinician_can_read_the_medicine_but_the_log_cannot(client):
    member = Member(client, allergies=[], medications="zolpidem")
    member.cart(_1001=1)
    member.ok("POST", "/api/session/approval")
    key = {"X-Reviewer-Key": "reviewer-key"}
    request = client.get("/api/review", headers=key).json()[0]
    assert "zolpidem" in str(request["reasons"]) and "zolpidem" not in str(request["bundle"])
    no = {"role": "AME", "approve": False, "reviewer": "Dr Demo"}
    decided = client.post(f"/api/review/{request['id']}", json=no, headers=key).json()
    assert decided["status"] == "REJECTED"
    assert "zolpidem" not in str(member.ok("GET", "/api/session/trace"))


# --- evaluation -----------------------------------------------------------------------

ADMIN = {"X-Admin-Key": "admin-key"}


def _graded(client):
    client.app.state.service.evals.drain()
    return client.get("/api/admin/evaluation", headers=ADMIN).json()


def test_a_whole_visit_is_traced_checked_and_stored_sealed(client, settings):
    mike = Member(client, medications="lisinopril, Zorbamax")
    mike.ok("GET", "/api/session/starter")
    mike.ok("GET", "/api/recommendations?q=back pain")
    mike.ok("POST", "/api/session/chat", {"text": "add 1344"})
    mike.cart(_1344=1, _1332=1)
    mike.ok("POST", "/api/session/choice", {"kind": "clinician"})
    for role in mike.ok("POST", "/api/session/approval")["reasons"]:
        approve = {"role": role, "approve": True, "reviewer": "Demo"}
        mike.ok("POST", "/api/simulate/clinician", approve)
    assert mike.pay().status_code == 200
    s = _graded(client)
    assert {"suggest_items", "search_items", "chat", "review_order", "choose_option",
            "checkout"} <= set(s["runs"])  # fmt: skip
    assert s["queue"] == [] and s["waiting"] == 0  # every exact check passed
    assert all(r["rate"] == 1 for r in s["evaluators"])
    stored = b"".join(p.read_bytes() for p in settings.data_dir.glob("evals.db*"))
    for secret in (b"Mike Smith", b"HS1234567", b"Hangar", b"lisinopril", b"aspirin", b"Zorbamax"):
        assert secret not in stored
    chats = client.app.state.service.evals.store.rows("SELECT * FROM traces WHERE run = 'chat'")
    assert client.app.state.service.evals.store.trace(chats[0]["trace_id"]).private


def test_studio_and_other_agents_are_traced(client):
    client.post("/api/studio/editions", json={"name": "Pilots", "needs": ["pain"]}, headers=ADMIN)
    client.post("/api/studio/kits", json={"items": ["1344"], "demo_data": True}, headers=ADMIN)
    data = {"cart": {"1095": 1}, "age_group": "18_to_64", "allergies": ["Aspirin"],
            "medications": [], "conditions": [], "is_pilot": False}  # fmt: skip
    body = {"jsonrpc": "2.0", "id": 1, "method": "SendMessage",
            "params": {"message": {"parts": [{"data": data}]}}}  # fmt: skip
    client.post("/a2a", json=body, headers={"X-A2A-Key": "a2a-key"})
    s = _graded(client)
    assert {"make_kit", "a2a"} <= set(s["runs"]) and s["queue"] == []


def test_a_wrong_price_is_held_back_and_a_low_rating_is_reviewed(client, monkeypatch):
    mike = Member(client)
    agent = client.app.state.service.chat_agent
    monkeypatch.setattr(agent, "reply", lambda s, t: _say(s, "#1004 Ibuprofen is **$0.01**"))
    answer = mike.ok("POST", "/api/session/chat", {"text": "price of 1004"})
    assert "0.01" not in str(answer) and "held it back" in answer["answer"]
    assert _graded(client)["queue"] == []
    mike.ok("POST", "/api/session/feedback", {"rating": 1, "comment": ""})
    queue = _graded(client)["queue"]
    assert queue and "low rating" in str(queue[0]["reasons"])

    trace_id = queue[0]["trace_id"]
    detail = client.get(f"/api/admin/evaluation/{trace_id}", headers=ADMIN).json()
    assert detail["trace"]["spans"] and detail["results"]
    events = client.get("/api/admin/events", headers=ADMIN).json()
    assert any(e["event"] == "trace_viewed" for e in events)
    ruling = {"real": True, "reviewer": "Pat Lee", "expect": {"includes": ["$6.00"]},
              "text": "show me 1004", "no_personal_details": True}  # fmt: skip
    path = f"/api/admin/evaluation/{trace_id}"
    chat = detail["can_be_a_test"]
    assert client.post(path, json=ruling, headers=ADMIN).status_code == (200 if chat else 409)
    assert len(client.get("/api/admin/evaluation/tests", headers=ADMIN).json()) == int(chat)


def _say(session, text):
    from src.sales.agent import Message

    session.messages.append(Message(role="agent", text=text))
    return text


def test_evaluation_needs_the_admin_key(client):
    for path in ("", "/tests", "/abc"):
        assert client.get(f"/api/admin/evaluation{path}").status_code == 401
    assert client.post("/api/admin/evaluation/abc", json={"real": True}).status_code == 401
    assert client.get("/api/admin/evaluation/abc", headers=ADMIN).status_code == 404


def test_supplements_use_the_medicines_already_given(client):
    member = Member(client, medications="warfarin")
    found = member.ok("POST", "/api/supplements/find", {"question": "melatonin for sleep"})
    assert any(h["name"] == "Melatonin" for h in found["held"])
    assert not any("melatonin" in o["title"].lower() for o in found["offers"])
    assert client.post("/api/supplements/find", json={"question": "sleep"}).status_code == 401
