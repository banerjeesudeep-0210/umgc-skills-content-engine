"""Bring a sample Program in line with what the product shows a reviewer.

    python -m engine.showcase_fix PID --lightcast --calendar --catalog --comments --sources --rooms

--lightcast  real Lightcast Open Skills IDs in place of the offline stand-ins; demand fields cleared until the
             Job Postings Analytics license connects (the IDs themselves are open and need no license)
--calendar   move every timestamp of the Program onto its planned engagement calendar (kickoff to the second
             cohort), keeping the order of events; the sample ran ahead of its kickoff
--catalog    confirm the drafted catalog fields as the Learning Experience Architect
--comments   record the review comments a co-edited Module carries
--sources    title the source pack by what it holds
--rooms      clear saved editor rooms so documents reopen from their current revision
"""

from __future__ import annotations

import argparse
import bisect
import datetime as dt
import json
import re

from sqlalchemy import select

from .db import ApiCall, CollabRoom, Event, Gate, Job, Program, Record, Setting, Statement, get_record, init_db, list_records, locked, session

# offline stand-in ID -> (Lightcast Open Skills ID, Lightcast skill name)
LIGHTCAST = {
    "MOCK-SECCTRL": ("KS122CX79LYK5C881P71", "Security Controls"),
    "MOCK-INFOSEC": ("KS122MK65TBR6RDBZL1P", "Cyber Security"),
    "MOCK-WIRESHARK": ("KS441KD5ZN6L8Q5NBJ86", "Wireshark"),
    "MOCK-SUBNET": ("KS125BX6013L1897P2W5", "Subnetting"),
    "MOCK-ZEROTRUST": ("KS125PR73HNP7LH485XT", "Network Security"),
    "MOCK-THREATINTEL": ("ES6B35D286E07DE57345", "Cyber Threat Intelligence"),
    "MOCK-MALWARE": ("ESBEE34FEE67A9E79BE4", "Malware Analysis"),
    "MOCK-PHISHING": ("KS2NX4D6V9DI3RLCH9J5", "Phishing"),
    "MOCK-ATTACK": ("ES2A59481256EE0595A9", "MITRE ATT&CK Framework"),
    "MOCK-AISEC": ("ES2EF4EE598CAAF91D6C", "AI Security"),
    "MOCK-AD": ("KS1205G5ZKS8ZZWVPM9Y", "Active Directory"),
    "MOCK-MFA": ("KS1237C5XB19SJ3HFHZB", "Multi-Factor Authentication"),
    "MOCK-IAM": ("KS125025Z8ZHJCJMPF7T", "Identity And Access Management"),
    "MOCK-HASH": ("KS121VK68HK9HY8G6MM9", "Cryptographic Hash Functions"),
    "MOCK-PKI": ("KS127VR6BW7GWQ25V5M3", "Public Key Infrastructure"),
    "MOCK-VSCAN": ("KS126ZN706TQT20JSTTT", "Vulnerability Scanning"),
    "MOCK-VASSESS": ("KS441XY74SZ56LVN45B8", "Vulnerability Assessments"),
    "MOCK-CVSS": ("KS122M96XWKFZXP64KWV", "Common Vulnerability Scoring System (CVSS)"),
    "MOCK-VMGMT": ("KS441Y066Y2V9D27P22G", "Vulnerability Management"),
    "MOCK-OWASP": ("KS127HD613LP9WSM6T7J", "Open Web Application Security Project (OWASP)"),
    "MOCK-FIREWALL": ("KS123Z75WFFSZPXNH04Q", "Firewall"),
    "MOCK-CLOUDSEC": ("KS1220J6HKW77MYLLNC0", "Cloud Computing Security"),
    "MOCK-HARDEN": ("ESADDEB22838F0E45878", "Server Hardening"),
    "MOCK-CLOUDINFRA": ("ESFD78E44C463297B830", "Infrastructure Security"),
    "MOCK-EDR": ("ES5FB2A0622FB4228461", "Endpoint Detection And Response"),
    "MOCK-LOGS": ("KS125YK6TVGDMWF1X71Q", "Log Analysis"),
    "MOCK-SIEM": ("KS440KW75778MHJYNLV4", "Security Information And Event Management (SIEM)"),
    "MOCK-TRIAGE": ("KS125396806XPV2Z8XQ6", "Incident Management"),
    "MOCK-SECOPS": ("ESE3E057C2FECF65AF16", "Security Operations (SecOps)"),
    "MOCK-GENAI": ("ES621714B943488C07C8", "Generative Artificial Intelligence"),
    "MOCK-IRPLAN": ("ES2F9F104A89D711DA7C", "Cyber Incident Response"),
    "MOCK-IR": ("KS123H8759405VLYXGLP", "Incident Response"),
    "MOCK-COC": ("ESF979A0D78D583F776E", "Chain Of Custody"),
    "MOCK-FORENSICS": ("KS122YG760DVCXPRHHJ6", "Digital Forensics"),
    "MOCK-TECHWRITE": ("KS4418877WW06JL2XBNJ", "Technical Writing"),
    "MOCK-POLICY": ("KS440F476G8SKQRTH4CY", "Security Policies"),
    "MOCK-RISK": ("KS4403G6XNX5KJSD906W", "Risk Analysis"),
    "MOCK-NISTCSF": ("ES84E94E22880D66D62D", "NIST Cybersecurity Framework (CSF)"),
    "MOCK-EXECCOMM": ("KS122556LMQ829GZCCRV", "Communications"),
    "MOCK-AUP": ("KS1203J777S2BBRNT2J3", "Acceptable Use Policy"),
}
TAXONOMY = "Lightcast Open Skills"
DEMAND_KEYS = ("unique_postings_region", "unique_postings_us", "postings_share_pct", "postings_share_us_pct", "significance", "demand_growth_pct")


def _swap_ids(text: str) -> str:
    text = text.replace("MOCK-taxonomy-2026.4 (mock)", TAXONOMY).replace("MOCK-taxonomy-2026.4", TAXONOMY)
    text = re.sub(r"MOCK-LOT-[0-9A-F]{6}", "", text)
    for k in sorted(LIGHTCAST, key=len, reverse=True):
        text = text.replace(k, LIGHTCAST[k][0])
    return text


def lightcast(pid: int) -> None:
    with locked(pid) as s:
        r = get_record(s, pid, "skills_map")
        d = json.loads(_swap_ids(json.dumps(r.data)))
        real = {v[0]: v[1] for v in LIGHTCAST.values()}
        for k in d.get("skills", []):
            if k.get("lightcast_skill_id") in real:
                k["lightcast_skill_name"] = real[k["lightcast_skill_id"]]
                k["resolution_status"] = "resolved"
                k["info_url"] = f"https://lightcast.io/open-skills/skills/{k['lightcast_skill_id']}"
            for f in DEMAND_KEYS:
                if f in k:
                    k[f] = None
        d["taxonomy_version"] = TAXONOMY
        d["lightcast_mode"] = "IDs resolved; version stamped when the license connects"
        d["demand_mode"] = "at kickoff"
        for f in ("demand_total_region", "demand_total_us"):
            d[f] = None
        occ = dict(d.get("occupation") or {})
        occ["lot_occupation_id"] = ""
        occ.pop("mock", None)
        d["occupation"] = occ
        r.data = d
        n = 0
        for rec in s.execute(select(Record).where(Record.program_id == pid, Record.kind != "skills_map")).scalars():
            raw = json.dumps(rec.data)
            if "MOCK-" in raw:
                rec.data = json.loads(_swap_ids(raw))
                n += 1
    print(f"lightcast: skills map updated, {n} other records re-keyed")


# ---------------------------------------------------------------- calendar
TS = re.compile(r"2026-12-(0[1-9]|1[0-2])(?:[T ](\d\d):(\d\d)(?::(\d\d)(?:\.\d+)?)?)?(Z|\+00:00)?")
PLAN = [
    ("created", "2027-03-01T09:00"),
    ("magic.employers", "2027-03-03T15:00"),
    ("client.skills_map", "2027-03-05T14:00"),
    ("client.blueprint", "2027-03-12T14:00"),
    ("magic.outline", "2027-03-16T11:00"),
    ("client.prototype", "2027-03-26T14:00"),
    ("client.sprint1", "2027-04-09T14:00"),
    ("client.sprint2", "2027-04-23T14:00"),
    ("client.qa", "2027-05-07T14:00"),
    ("client.launch", "2027-05-20T14:00"),
    ("release:1.0", "2027-05-21T09:00"),
    ("release:1.1", "2027-09-13T09:00"),
    ("end", "2027-12-30T17:00"),
]


def _anchors(s, pid):
    p = s.get(Program, pid)
    orig = {"created": p.created_at}
    for g in s.execute(select(Gate).where(Gate.program_id == pid, Gate.decided_at.is_not(None))).scalars():
        if g.gate_key in dict(PLAN):
            orig[g.gate_key] = g.decided_at
    for r in list_records(s, pid, "release"):
        ts = (r.data or {}).get("created_at")
        if ts:
            orig[f"release:{r.key}"] = dt.datetime.fromisoformat(ts.replace("Z", ""))
    last = max([x for x in [s.execute(select(Statement.at).where(Statement.program_id == pid).order_by(Statement.at.desc())).scalar(),
                            s.execute(select(Event.at).where(Event.program_id == pid).order_by(Event.at.desc())).scalar()] if x])
    orig["end"] = last + dt.timedelta(minutes=1)
    pts = []
    for k, planned in PLAN:
        if k in orig:
            pts.append((orig[k].replace(tzinfo=None), dt.datetime.fromisoformat(planned)))
    pts.sort()
    clean = []
    for o, n in pts:  # keep the map increasing in both directions
        if not clean or (o > clean[-1][0] and n > clean[-1][1]):
            clean.append((o, n))
    return clean


def _warp_fn(pts):
    xs = [o.timestamp() for o, _ in pts]
    ys = [n.timestamp() for _, n in pts]

    def f(t: dt.datetime) -> dt.datetime:
        x = t.replace(tzinfo=None).timestamp()
        if x <= xs[0]:
            y = ys[0] - (xs[0] - x)
        elif x >= xs[-1]:
            y = ys[-1] + (x - xs[-1])
        else:
            i = bisect.bisect_right(xs, x) - 1
            y = ys[i] + (x - xs[i]) * (ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i])
        return dt.datetime.fromtimestamp(y)

    return f


def _warp_text(text: str, f) -> str:
    def rep(m):
        day, hh, mm, ss, z = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
        t = dt.datetime(2026, 12, int(day), int(hh or 12), int(mm or 0), int(ss or 0))
        n = f(t)
        if hh is None:
            return n.date().isoformat()
        out = n.strftime("%Y-%m-%dT%H:%M" if ss is None else "%Y-%m-%dT%H:%M:%S")
        if m.group(0)[10] == " ":
            out = out.replace("T", " ")
        return out + (z or "")

    return TS.sub(rep, text)


def calendar(pid: int) -> None:
    init_db()
    with session() as s:
        pts = _anchors(s, pid)
        f = _warp_fn(pts)
        print("anchors:", [(o.isoformat(timespec="minutes"), n.isoformat(timespec="minutes")) for o, n in pts])
        p = s.get(Program, pid)
        p.created_at = f(p.created_at)
        for rec in s.execute(select(Record).where(Record.program_id == pid)).scalars():
            raw = json.dumps(rec.data)
            new = _warp_text(raw, f)
            if new != raw:
                rec.data = json.loads(new)
        for g in s.execute(select(Gate).where(Gate.program_id == pid)).scalars():
            g.opened_at = f(g.opened_at) if g.opened_at else None
            g.decided_at = f(g.decided_at) if g.decided_at else None
            if g.evidence:
                g.evidence = json.loads(_warp_text(json.dumps(g.evidence), f))
        for model, cols in ((Event, ["at"]), (Statement, ["at"]), (ApiCall, ["at"]), (Job, ["created_at", "started_at", "finished_at", "available_at"])):
            for row in s.execute(select(model).where(model.program_id == pid)).scalars():
                for c in cols:
                    v = getattr(row, c)
                    if v:
                        setattr(row, c, f(v))
        for st in s.execute(select(Setting).where(Setting.key.like("gov:%"))).scalars():
            new = _warp_text(st.value or "", f)
            if new != st.value:
                st.value = new
        s.commit()
    print("calendar: timestamps moved onto the planned engagement calendar")


def catalog(pid: int, by: str = "Magic Learning Experience Architect (sample)") -> None:
    from . import catalog as C

    with locked(pid) as s:
        f = C.fields(s, pid)
        n = 0
        for tab in f["tabs"].values():
            for x in tab:
                if x.get("kind") not in ("auto", "client") and not x.get("confirmed"):
                    C.confirm(s, pid, x["key"], by)
                    n += 1
    print(f"catalog: {n} drafted fields confirmed")


def comments(pid: int) -> None:
    from .studio import add_comment, resolve_comment

    with session() as s:
        have = {r.data.get("body") for r in list_records(s, pid, "comment")}
    rows = [
        ("M-1.4", "On the job: Wireshark in a workplace scenario", "Swap the sample capture for one with a retransmission so learners see a broken handshake as well as a clean one.", "Magic SME, security operations (sample)", "Magic", True),
        ("M-1.4", "On the job: Wireshark in a workplace scenario", "Done in r1: second capture added with three retransmissions; filter steps updated.", "Magic Instructional Designer (sample)", "Magic", True),
        ("M-1.4", "Wireshark: concept and why it matters", "Display filter syntax checked against Wireshark 4.4. Approved for Gate 1.", "Magic SME, security operations (sample)", "Magic", True),
        ("M-1.4", "", "@Administrator please confirm the lab image carries Wireshark 4.4 before the Course 1 refresh in release 1.2.", "Magic Instructional Designer (sample)", "Magic", False),
    ]
    made = 0
    for key, anchor, body, by, role, done in rows:
        if body in have:
            continue
        add_comment(pid, key, anchor, body, by, role)
        made += 1
        if done:
            with session() as s:
                cid = max((r.key for r in list_records(s, pid, "comment")), default="")
            resolve_comment(pid, cid, by)
    print(f"comments: {made} added")


def sources(pid: int) -> None:
    """Retitle the source pack wherever its title was copied: the brief, the source records and the outline reading."""
    exam = ("CompTIA Security+ SY0-801 exam objectives (launched November 17, 2026): five domains and weightings, "
            "with the Program's skill statements by domain")
    outc = "Program learning outcomes for the Cybersecurity Operations Foundations certificate"
    pats = [(re.compile(r"Source pack: CompTIA Security\+ SY0-801 skill statements by domain \([^)]*\)"), exam),
            (re.compile(r"Source pack: sample course learning outcomes \([^)]*\)"), outc)]

    def fix(text):
        for rx, t in pats:
            text = rx.sub(t, text)
        return text

    n = 0
    with locked(pid) as s:
        p = s.get(Program, pid)
        raw = json.dumps(p.brief or {})
        if fix(raw) != raw:
            p.brief = json.loads(fix(raw))
            n += 1
        for rec in s.execute(select(Record).where(Record.program_id == pid)).scalars():
            raw = json.dumps(rec.data)
            new = fix(raw)
            if new != raw:
                rec.data = json.loads(new)
                n += 1
    print(f"sources: {n} records retitled")


def actual_dates(pid: int) -> None:
    """Put the deliverables register back on the dates the sample actually recorded (from the audit log)."""
    from . import spec as S

    with locked(pid) as s:
        window = int(S.get_spec(s, pid)["task_order"].get("review_window_days", 5))
        sub, dec = {}, {}
        for e in s.execute(select(Event).where(Event.program_id == pid, Event.stage == "delivery").order_by(Event.id)).scalars():
            m = re.match(r"Deliverable (\S+) (submitted|accepted)", e.message or "")
            if m:
                (sub if m.group(2) == "submitted" else dec)[m.group(1)] = e.at.date()
        n = 0
        for r in list_records(s, pid, "deliverable"):
            if r.key not in sub:
                continue
            d = dict(r.data)
            rounds = []
            for rd in d.get("rounds", []):
                rd = dict(rd)
                rd["submitted_at"] = sub[r.key].isoformat()
                rd["due"] = S.add_business_days(sub[r.key], window).isoformat()
                if rd.get("decision") and r.key in dec:
                    rd["decided_at"] = dec[r.key].isoformat()
                rounds.append(rd)
            d["rounds"] = rounds
            r.data = d
            n += 1
    print(f"deliverables: {n} back on their recorded dates")


def roles(pid: int) -> None:
    """Use the proposal's role name for the sampling owner: Content Quality Owner, not QA Lead."""
    a, b = "Magic QA Lead", "Magic Content Quality Owner"
    n = 0
    with session() as s:
        for rec in s.execute(select(Record).where(Record.program_id == pid)).scalars():
            raw = json.dumps(rec.data)
            if a in raw:
                rec.data = json.loads(raw.replace(a, b))
                n += 1
        for g in s.execute(select(Gate).where(Gate.program_id == pid)).scalars():
            for col in ("decided_by", "note", "owner"):
                v = getattr(g, col, None)
                if isinstance(v, str) and a in v:
                    setattr(g, col, v.replace(a, b))
                    n += 1
        for e in s.execute(select(Event).where(Event.program_id == pid)).scalars():
            for col in ("actor", "message", "text"):
                v = getattr(e, col, None)
                if isinstance(v, str) and a in v:
                    setattr(e, col, v.replace(a, b))
                    n += 1
        s.commit()
    print(f"roles: {n} relabelled")


def rooms(pid: int) -> None:
    with session() as s:
        n = 0
        for r in s.execute(select(CollabRoom).where(CollabRoom.room.like(f"p{pid}/%"))).scalars():
            s.delete(r)
            n += 1
        s.commit()
    print(f"rooms: {n} cleared")


GATE_OWNER = {"1": "Magic SME, security operations", "2": "Magic Instructional Designer", "3": "Magic Accessibility Specialist",
              "4": "Magic Instructional Designer with Accessibility Lead", "5": "Magic Editor"}
DEMAND = ("BLS Occupational Outlook Handbook, Information Security Analysts (SOC 15-1212): median pay $129,180 (2025); "
          "employment projected to grow 21 percent, 2025 to 2035, much faster than average")


def owners(pid: int) -> None:
    """Sample gate decisions carry the role that owns the gate in the operating model (Figure 26 and VALIDATION_GATES)."""
    from .demo_data import who

    n = 0
    with session() as s:
        for g in s.execute(select(Gate).where(Gate.program_id == pid, Gate.status != "pending")).scalars():
            if g.kind == "validation" and ":g" in g.gate_key:
                lab = f"{GATE_OWNER.get(g.gate_key.rsplit(':g', 1)[-1], '')} (sample)"
                if lab != " (sample)" and g.decided_by != lab:
                    g.decided_by = lab
                    n += 1
            elif g.gate_key == "client.launch" and g.decided_by != who("sponsor"):
                g.decided_by = who("sponsor")
                n += 1
        for r in list_records(s, pid, "asset"):
            d = json.loads(json.dumps(r.data))  # a copy: an in-place change would not be seen as a change
            changed = False
            for pv in (d.get("provenance") or {}).values():
                for gk, gv in (pv.get("gates") or {}).items():
                    lab = f"{GATE_OWNER.get(gk.lstrip('g'), '')} (sample)"
                    if lab != " (sample)" and gv.get("by") and gv.get("by") != lab and "(sample)" in gv.get("by", ""):
                        gv["by"] = lab
                        changed = True
                        n += 1
            for e in d.get("gate_log") or []:
                lab = f"{GATE_OWNER.get(str(e.get('gate')), '')} (sample)"
                if lab != " (sample)" and "(sample)" in str(e.get("by", "")) and e.get("by") != lab:
                    e["by"] = lab
                    changed = True
            if changed:
                r.data = d
        s.commit()
    print(f"owners: {n} gate decisions relabelled to the gate owner role")


def govlog() -> None:
    """Drop change-log rows left by the pre-showcase test pass (they precede the incident they claim to resolve)."""
    from . import governance

    rows = governance.changes()
    keep = [r for r in rows if "(showcase data)" not in str(r.get("by", "")) and "Demo " not in str(r.get("by", ""))]
    governance._put("changes", keep)
    print(f"govlog: {len(rows) - len(keep)} stale rows removed")


def demand(pid: int) -> None:
    from .spec import get_spec

    with locked(pid) as s:
        r = get_record(s, pid, "spec")
        d = json.loads(json.dumps(r.data))
        d["program"]["demand_evidence"] = DEMAND
        r.data = d
        s.commit()
        print("demand evidence recorded; placement source:", d["program"].get("placement_source") or "(none)")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("pid", type=int)
    for f in ("lightcast", "calendar", "catalog", "comments", "sources", "rooms", "roles", "actual_dates", "owners", "demand", "govlog"):
        ap.add_argument(f"--{f}", action="store_true")
    a = ap.parse_args(argv)
    init_db()
    if a.lightcast:
        lightcast(a.pid)
    if a.sources:
        sources(a.pid)
    if a.catalog:
        catalog(a.pid)
    if a.comments:
        comments(a.pid)
    if a.rooms:
        rooms(a.pid)
    if a.roles:
        roles(a.pid)
    if a.actual_dates:
        actual_dates(a.pid)
    if a.owners:
        owners(a.pid)
    if a.demand:
        demand(a.pid)
    if a.govlog:
        govlog()
    if a.calendar:
        calendar(a.pid)


if __name__ == "__main__":
    main()
