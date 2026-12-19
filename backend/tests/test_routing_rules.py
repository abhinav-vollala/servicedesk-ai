"""Routing, priority rules and the protection of human decisions."""
import json

from app.models import AutomationRule, Ticket, WorkflowEvent
from app.workflow import rules as rules_mod
from tests.wf_helpers import add_rule, fresh, make_ticket, uid


def least_loaded(client, admin, position=100, **action):
    return add_rule(client, admin, "routing", "pool", {}, {"assign": "least_loaded", **action}, position)


# ---------------------------------------------------------------- routing
def test_without_rules_a_ticket_stays_unassigned_and_admins_are_told(client, people, db):
    t = make_ticket(client, people["emp1"])
    assert t["assignee"] is None
    from app.models import Notification

    assert [n.kind for n in db.query(Notification).filter_by(user_id=uid(db, "admin@t.com"))] == ["ticket_unassigned"]


def test_least_loaded_agent_gets_the_ticket_and_ties_go_to_the_lowest_id(client, people, db):
    least_loaded(client, people["admin"])
    first = make_ticket(client, people["emp1"])
    assert first["assignee"]["email"] == "agent1@t.com"          # both idle: lowest id wins
    second = make_ticket(client, people["emp1"])
    assert second["assignee"]["email"] == "agent2@t.com"         # agent1 has one open ticket now
    third = make_ticket(client, people["emp1"])
    assert third["assignee"]["email"] == "agent1@t.com"          # 1 vs 1 again: lowest id


def test_tie_breaking_is_deterministic_across_repeated_calls(client, people, db):
    ids = rules_mod.agent_loads(db)
    assert ids == rules_mod.agent_loads(db) == sorted(ids)
    assert [i for _, i in ids] == sorted(i for _, i in ids)  # all zero load: ordered by id


def test_resolved_tickets_do_not_count_as_load(client, people, db):
    least_loaded(client, people["admin"])
    a = make_ticket(client, people["emp1"])
    client.patch(f"/api/tickets/{a['id']}", headers=people["agent1"], json={"status": "resolved"})
    assert make_ticket(client, people["emp1"])["assignee"]["email"] == "agent1@t.com"  # agent1 is free again


def test_inactive_agents_are_never_chosen(client, people, db):
    least_loaded(client, people["admin"])
    client.patch(f"/api/users/{uid(db, 'agent1@t.com')}", headers=people["admin"], json={"is_active": False})
    assert make_ticket(client, people["emp1"])["assignee"]["email"] == "agent2@t.com"


def test_a_pool_restricts_the_candidates(client, people, db):
    least_loaded(client, people["admin"], agent_ids=[uid(db, "agent2@t.com")])
    for _ in range(3):
        assert make_ticket(client, people["emp1"])["assignee"]["email"] == "agent2@t.com"


def test_specific_agent_rule_and_first_match_by_position(client, people, db):
    add_rule(client, people["admin"], "routing", "network to agent2", {"categories": ["Network"]}, {"assign": "agent", "agent_id": uid(db, "agent2@t.com")}, position=10)
    least_loaded(client, people["admin"], position=50)
    net = make_ticket(client, people["emp1"], "VPN is down for me", "My VPN client cannot connect from home.", "Network")
    other = make_ticket(client, people["emp1"])
    assert net["assignee"]["email"] == "agent2@t.com" and other["assignee"]["email"] == "agent1@t.com"


def test_rules_with_equal_position_run_in_id_order(client, people, db):
    add_rule(client, people["admin"], "routing", "first", {}, {"assign": "agent", "agent_id": uid(db, "agent2@t.com")}, position=5)
    add_rule(client, people["admin"], "routing", "second", {}, {"assign": "agent", "agent_id": uid(db, "agent1@t.com")}, position=5)
    assert make_ticket(client, people["emp1"])["assignee"]["email"] == "agent2@t.com"


def test_rule_whose_agent_became_inactive_falls_through_to_the_next_rule(client, people, db):
    add_rule(client, people["admin"], "routing", "agent1 only", {}, {"assign": "agent", "agent_id": uid(db, "agent1@t.com")}, position=1)
    least_loaded(client, people["admin"], position=2)
    client.patch(f"/api/users/{uid(db, 'agent1@t.com')}", headers=people["admin"], json={"is_active": False})
    assert make_ticket(client, people["emp1"])["assignee"]["email"] == "agent2@t.com"


def test_disabled_rules_are_ignored_and_corrupt_rules_never_break_a_ticket(client, people, db):
    rule = least_loaded(client, people["admin"])
    client.patch(f"/api/automation/rules/{rule['id']}", headers=people["admin"], json={"enabled": False})
    assert make_ticket(client, people["emp1"])["assignee"] is None
    client.patch(f"/api/automation/rules/{rule['id']}", headers=people["admin"], json={"enabled": True})
    db.add(AutomationRule(kind="routing", name="garbage", conditions_json="not json", action_json='{"assign": "root"}', position=0))
    db.commit()
    r = client.post("/api/tickets", headers=people["emp1"], json={"title": "Printer offline", "description": "printer is offline again"})
    assert r.status_code == 201 and r.json()["assignee"]["email"] == "agent1@t.com"  # the valid rule still works


# ---------------------------------------------------------------- human decisions are protected
def test_human_assigned_ticket_is_never_reassigned_by_automation(client, people, db):
    t = make_ticket(client, people["emp1"])
    client.patch(f"/api/tickets/{t['id']}", headers=people["agent2"], json={"assignee_id": uid(db, "agent2@t.com")})
    least_loaded(client, people["admin"])
    add_rule(client, people["admin"], "routing", "everything to agent1", {}, {"assign": "agent", "agent_id": uid(db, "agent1@t.com")}, position=1)
    run = client.post(f"/api/tickets/{t['id']}/automation/run", headers=people["agent2"]).json()
    assert fresh(db, t["id"]).assignee_id == uid(db, "agent2@t.com") and fresh(db, t["id"]).assignee_source == "human"
    route = next(s for s in run["steps"] if s["step"] == "route")
    assert route["status"] == "skipped" and "person" in route["outcome"]
    assert client.get("/api/workflow/approvals", headers=people["admin"]).json() == []  # no approval is even requested


def test_a_person_unassigning_is_also_respected(client, people, db):
    least_loaded(client, people["admin"])
    t = make_ticket(client, people["emp1"])
    assert t["assignee"] is not None
    client.patch(f"/api/tickets/{t['id']}", headers=people["admin"], json={"assignee_id": None})
    client.post(f"/api/tickets/{t['id']}/automation/run", headers=people["admin"])
    got = fresh(db, t["id"])
    assert got.assignee_id is None and got.assignee_source == "human"


def test_human_priority_is_never_lowered_or_raised_by_rules(client, people, db):
    add_rule(client, people["admin"], "priority", "printers are low", {"keywords": ["printer"]}, {"set_priority": "Low"})
    t = make_ticket(client, people["emp1"])
    assert t["priority"] == "Low"                                   # nobody had decided: the rule applies
    client.patch(f"/api/tickets/{t['id']}", headers=people["agent1"], json={"priority": "High"})
    client.post(f"/api/tickets/{t['id']}/automation/run", headers=people["admin"])
    got = fresh(db, t["id"])
    assert got.priority == "High" and got.priority_source == "human"


def test_employee_chosen_category_is_kept_but_other_is_classified(client, people, db):
    chosen = make_ticket(client, people["emp1"], "Printer shows offline", "The printer is offline.", "Network")
    assert chosen["category"] == "Network"                           # classifier would say Hardware; a person chose
    left = make_ticket(client, people["emp1"], "Printer shows offline", "The printer is offline.", "Other")
    assert left["category"] == "Hardware"
    assert fresh(db, chosen["id"]).category_source == "human" and fresh(db, left["id"]).category_source == "automation"


def test_human_edits_stamp_the_field_sources(client, people, db):
    t = make_ticket(client, people["emp1"])
    client.patch(f"/api/tickets/{t['id']}", headers=people["agent1"], json={"category": "Email", "priority": "Low"})
    got = fresh(db, t["id"])
    assert (got.category_source, got.priority_source) == ("human", "human")
    t2 = make_ticket(client, people["emp1"], "Printer offline", "The office printer is offline.")
    client.post(f"/api/tickets/{t2['id']}/escalate", headers=people["agent1"], json={"reason": "needs attention"})
    assert fresh(db, t2["id"]).priority_source == "human"


def test_apply_triage_by_an_agent_counts_as_a_human_decision(client, people, db):
    t = make_ticket(client, people["emp1"], "VPN keeps disconnecting", "My VPN keeps dropping every few minutes at home.", "Other")
    assert fresh(db, t["id"]).category_source == "automation"        # intake classified it
    client.patch(f"/api/tickets/{t['id']}", headers=people["agent1"], json={"assignee_id": uid(db, "agent1@t.com")})
    r = client.post(f"/api/tickets/{t['id']}/assist/apply-triage", headers=people["agent1"], json={"apply_category": True})
    assert r.status_code == 200, r.text
    assert fresh(db, t["id"]).category_source == "human"             # an explicit Apply locks it, even if unchanged


# ---------------------------------------------------------------- priority rules
def test_priority_rule_beats_the_classifier_and_records_why(client, people, db):
    add_rule(client, people["admin"], "priority", "security wording", {"keywords": ["ransomware"]}, {"set_priority": "Critical"})
    t = make_ticket(client, people["emp1"], "Strange popup", "A popup says ransomware has encrypted my files.")
    assert t["priority"] == "Critical"
    prio = db.query(WorkflowEvent).filter_by(ticket_id=t["id"], step="prioritise").one()
    assert "security wording" in prio.detail and "ransomware" in prio.detail


def test_keywords_match_whole_words_only():
    assert rules_mod.phrase_in("the lan is down", "lan") and not rules_mod.phrase_in("the plan is down", "lan")
    assert rules_mod.phrase_in("Data Breach!", "data breach") and not rules_mod.phrase_in("breaching", "breach")


def test_conditions_are_and_across_lists_or_within_lists(client, people, db):
    add_rule(client, people["admin"], "routing", "net+critical", {"categories": ["Network"], "priorities": ["High", "Critical"]}, {"assign": "agent", "agent_id": uid(db, "agent2@t.com")})
    a = make_ticket(client, people["emp1"], "VPN is down", "My VPN cannot connect.", "Network")
    assert a["assignee"] is None                                    # Network but Medium: does not match
    b = make_ticket(client, people["emp1"], "VPN is down", "My VPN cannot connect, it is urgent.", "Network")
    assert b["priority"] in ("High", "Critical") and b["assignee"]["email"] == "agent2@t.com"


# ---------------------------------------------------------------- rule API validation
def test_rule_validation_rejects_bad_input(client, people, db):
    admin = people["admin"]
    bad = [
        ("routing", {"assign": "root"}), ("routing", {"assign": "agent"}),                       # missing agent
        ("routing", {"assign": "least_loaded", "agent_id": 1}), ("routing", {"assign": "agent", "agent_id": uid(db, "emp1@t.com")}),
        ("routing", {"assign": "least_loaded", "extra": 1}), ("priority", {"set_priority": "Urgent!!"}),
        ("priority", {"set_priority": "Low", "run": "rm -rf /"}), ("nonsense", {"x": 1}),
    ]
    for kind, action in bad:
        r = client.post("/api/automation/rules", headers=admin, json={"kind": kind, "name": "x1", "action": action})
        assert r.status_code in (400, 422), (kind, action, r.status_code)
    r = client.post("/api/automation/rules", headers=admin, json={"kind": "priority", "name": "ok", "action": {"set_priority": "Low"}, "conditions": {"keywords": ["a"]}})
    assert r.status_code == 422                                      # keyword too short
    r = client.post("/api/automation/rules", headers=admin, json={"kind": "priority", "name": "ok", "action": {"set_priority": "Low"}, "conditions": {"code": "__import__('os')"}})
    assert r.status_code == 422                                      # unknown condition key: rules are data, not code
    assert db.query(AutomationRule).count() == 0


def test_rule_crud_and_starter_rules_are_idempotent(client, people, db):
    admin = people["admin"]
    assert client.post("/api/automation/rules/starter", headers=admin).status_code == 200
    assert client.post("/api/automation/rules/starter", headers=admin).status_code == 200
    listed = client.get("/api/automation/rules", headers=admin).json()
    assert len(listed) == 2 and {r["kind"] for r in listed} == {"routing", "priority"}
    rid = listed[0]["id"]
    assert client.patch(f"/api/automation/rules/{rid}", headers=admin, json={"name": "Renamed", "position": 7}).json()["position"] == 7
    assert client.patch(f"/api/automation/rules/{rid}", headers=admin, json={"action": {"assign": "nope"}}).status_code == 422
    assert client.delete(f"/api/automation/rules/{rid}", headers=admin).status_code == 204
    assert client.delete(f"/api/automation/rules/{rid}", headers=admin).status_code == 404


def test_rerun_does_not_churn_when_the_current_assignee_already_satisfies_a_least_loaded_rule(client, people, db):
    """Regression: a re-run proposed a reassignment (and an approval) just because another agent was lighter."""
    least_loaded(client, people["admin"])
    a = make_ticket(client, people["emp1"])
    make_ticket(client, people["emp1"])
    make_ticket(client, people["emp1"])  # agent1 now has more open tickets than agent2
    for _ in range(2):
        r = client.post(f"/api/tickets/{a['id']}/automation/run", headers=people["admin"])
        route = next(s for s in r.json()["steps"] if s["step"] == "route")
        assert route["status"] == "skipped" and "no change needed" in route["outcome"]
    assert client.get("/api/workflow/approvals", headers=people["admin"]).json() == []
    assert fresh(db, a["id"]).assignee_id == uid(db, "agent1@t.com")


def test_an_inactive_assignee_set_by_automation_is_offered_a_reassignment_for_approval(client, people, db):
    least_loaded(client, people["admin"])
    a = make_ticket(client, people["emp1"])
    client.patch(f"/api/users/{uid(db, 'agent1@t.com')}", headers=people["admin"], json={"is_active": False})
    client.post(f"/api/tickets/{a['id']}/automation/run", headers=people["admin"])
    (approval,) = client.get("/api/workflow/approvals?status=pending", headers=people["admin"]).json()
    assert approval["action"] == "reassign" and fresh(db, a["id"]).assignee_id == uid(db, "agent1@t.com")
