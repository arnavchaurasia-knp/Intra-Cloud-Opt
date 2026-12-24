"""Local API for the ported cur-web frontend: python -m server.app --db SNAPSHOT.duckdb [--port 8080]

Speaks the subset of cur-web's job API the upload, job-list, job-status and report screens use, backed by THIS engine:
upload -> router (content only) -> pipeline -> report. 127.0.0.1 only: uploaded bills are customer data and are kept under
data/jobs/ (git-ignored). Endpoints the UI calls that this engine has no counterpart for answer with an empty, honest value.
"""
from __future__ import annotations

import argparse
import email
import email.policy
import json
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from adapters.aws import pipeline
from adapters.aws.catalog import loader, managed
from adapters.registry import ROUTES, SIGNATURES
from core.anchors import load_anchors
from core.paths import safe_path
from core.assertions import store as assertion_store
from core.assume import parameters as parameter_store
from adapters.aws.parameters import REGISTRY as PARAMETER_REGISTRY
from server import export
from core.report import report as rpt
from core.route.gate import route
from core.schema.route_record import GateOutcome

ROOT = Path(__file__).resolve().parents[1]
JOBS_DIR = ROOT / "data" / "jobs"
PARAMETERS = ROOT / "data" / "parameters.json"        # numeric assumption values (no defaults exist; a lever shows no figure until one is supplied)
ASSERTIONS = ROOT / "data" / "assertions.json"      # customer assertions (K3), one file, read afresh by every run
ENGINE = "intra-cloud-opt-v1"
USER = {"email": "local@localhost", "name": "Local user", "role": "user", "is_admin": False, "is_facets_employee": False,
        "local": True}   # no accounts, tickets, docs or bill library here: the UI hides those controls


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _money(m) -> float:
    return float(m.amount) if m is not None else 0.0


def summary_markdown(rep: rpt.Report, record) -> str:
    cur = rep.coverage.input_total.currency
    lo, hi = rep.headline_low, rep.headline_high
    head = f"{lo.amount:,.2f}" + ("" if lo == hi else f" to {hi.amount:,.2f}")
    wins = [r for r in rep.rows if r.status == "optimized" and r.saving_low is not None]
    wins.sort(key=lambda r: -(r.saving_high or r.saving_low).amount)
    out = [f"Identified as **{record.sniff.source_cloud} / {record.sniff.shape}** ({record.sniff.input_format.value}, "
           f"{record.sniff.confidence.value} confidence). Headline saving on the On-Demand basis: **{head} {cur}** of "
           f"{rep.coverage.input_total.amount:,.2f} {cur} billed. Like-for-like only, nothing is right-sized.", ""]
    out.append("## Where optimization wins")
    out += [f"- {r.label}: save {r.saving_low.amount:,.2f}" + ("" if r.saving_high == r.saving_low else f" to {r.saving_high.amount:,.2f}")
            + f" ({r.recommended or r.reason}; {r.confidence}, effort {r.effort})" for r in wins[:8]] or \
        ["- No line on this bill has a provable like-for-like saving yet."]
    if rep.headline_share is not None:
        out.insert(1, f"Headline is {rep.headline_share:.1%} of billed spend"
                      + ("" if rep.significant is None else (f", at or above the {rep.significance_bar:.0%} bar." if rep.significant
                                                              else f", below the {rep.significance_bar:.0%} bar.")))
    if rep.confirmed is not None and rep.confirmed.amount:
        out += ["", f"Customer-confirmed saving, counted separately: **{rep.confirmed.amount:,.2f} {cur}**."]
    if rep.potential is not None and rep.potential.amount:
        out += ["", f"Plus **{rep.potential.amount:,.2f} {cur}** if you confirm items the bill cannot show (not in the headline):"]
        asks = [r for r in rep.rows if r.potential_saving is not None and r.potential_saving.amount]
        asks.sort(key=lambda r: -r.potential_saving.amount)
        out += [f"- {r.label}: {r.potential_saving.amount:,.2f} if `{r.confirm_key}` holds" for r in asks[:8]]
    if rep.potential_upper is not None and rep.potential_upper.amount:
        out += ["", f"Upper bound, not an estimate: up to **{rep.potential_upper.amount:,.2f} {cur}** if cold S3 Standard data is infrequently accessed "
                    "(how often data is read is not on a bill)."]
    if rep.confirmed_upper is not None and rep.confirmed_upper.amount:
        out += ["", f"Customer-confirmed upper bound: up to **{rep.confirmed_upper.amount:,.2f} {cur}**."]
    out += ["", "## Caveats"] + [f"- {n}" for n in rep.notes]
    share = rep.coverage.actionable_share
    out += ["", "## Confidence",
            f"- Classified share of spend: {rep.coverage.classified_share:.1%}." if rep.coverage.classified_share is not None else "- No positive spend.",
            f"- Share of spend that can be acted on today: {share:.1%}." if share is not None else ""]
    return "\n".join(out)


class Job:
    def __init__(self, jid: str, prospect: str, filename: str, path: Path, region: str = ""):
        self.id, self.prospect, self.filename, self.path = jid, prospect, filename, path
        self.region = region              # chosen at upload, only for lines that name no region; "" = none chosen
        self.status, self.error, self.created = "pending", "", _now()
        self.phase, self.phase_n, self.logs = "", 0, []
        self.report: rpt.Report | None = None
        self.html = self.md = self.summary = ""
        self.record = None
        self.durations: dict = {}
        self.confidence = ""

    def log(self, level: str, msg: str):
        self.logs.append({"timestamp": _now(), "level": level, "logger": "engine", "message": msg,
                          "raw": f"{_now()} {level} {msg}"})

    def as_job(self) -> dict:
        return {"id": self.id, "owner": USER["email"], "prospect": self.prospect, "status": self.status,
                "aws_spend": float(self.report.coverage.input_total.amount) if self.report else None,
                "gcp_od": None, "error": self.error, "created_at": self.created, "engine": ENGINE, "engine_version": "1"}

    def as_run(self) -> dict:
        rep = self.report
        total, lo, hi = _money(rep.coverage.input_total), _money(rep.headline_low), _money(rep.headline_high)
        passthrough = sum(1 for r in rep.rows if r.status == "passthrough")
        return {"run_id": "r1", "ts_utc": self.created, "run_type": "initial", "instruction": None, "aws_total": total,
                "gcp_od": total - lo, "gcp_1yr_cud": total - hi, "gcp_3yr_cud": total - hi, "report_html": self.html,
                "report_md": self.md, "summary_md": self.summary, "mapped_rows": len(rep.rows) - passthrough,
                "passthroughs": passthrough, "confidence": self.confidence}


class State:
    def __init__(self, catalog, anchors):
        self.catalog, self.anchors, self.jobs = catalog, anchors, {}
        self.lock = threading.Lock()

    def regions(self) -> list[str]:
        return sorted({o.region_ref for o in self.catalog.offers})

    def run_job(self, job: Job):
        job.status = "running"
        job.durations = {}
        t0 = time.time()

        def done(num: int, name: str):
            nonlocal t0
            job.durations[name] = {"num": num, "name": name, "duration_seconds": round(time.time() - t0, 2), "completed_at": _now()}
            t0 = time.time()

        try:
            job.phase, job.phase_n = "route", 1
            rec = route(job.path, SIGNATURES, ROUTES)
            job.record = rec
            s = rec.sniff
            job.log("INFO", f"router: source={s.source_cloud} shape={s.shape} format={s.input_format.value} "
                            f"confidence={s.confidence.value} basis={s.cost_basis_hint.value}")
            job.log("INFO", "router evidence: " + ", ".join(s.evidence))
            job.log("INFO", f"gate: {rec.gate.outcome.value}: {rec.gate.reason}")
            done(1, "route")
            if rec.gate.outcome is not GateOutcome.PROCEED:
                raise pipeline.InputError(f"{rec.gate.outcome.value}: {rec.gate.reason}")
            job.phase, job.phase_n = "optimize", 2
            rep = pipeline.run(job.path, self.catalog, self.anchors, assertions=assertion_store.load(ASSERTIONS),
                               parameters=parameter_store.load(PARAMETERS), region_hint=job.region or None)
            done(2, "optimize")
            job.phase, job.phase_n = "report", 3
            job.report = rep
            job.html = rpt.render_html(rep, job.prospect or "Optimization report", "/api/assertions", f"/api/jobs/{job.id}/retry")
            job.md = rpt.render_text(rep)
            job.summary = summary_markdown(rep, rec)
            job.confidence = f"{rep.coverage.classified_share:.0%} classified" if rep.coverage.classified_share is not None else ""
            job.log("INFO", f"coverage reconciles to {rep.coverage.input_total.amount:,.2f}; headline "
                            f"{rep.headline_low.amount:,.2f} to {rep.headline_high.amount:,.2f}")
            done(3, "report")
            job.status = "done"
        except pipeline.InputError as e:
            job.status, job.error = "failed", str(e)
            job.log("ERROR", str(e))
        except Exception as e:                      # a crash is a failed job with its message, never a silent hang
            job.status, job.error = "failed", f"{type(e).__name__}: {e}"
            job.log("ERROR", job.error)


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EXPORTS = {   # ?format= -> (file suffix, content type, builder(report, title))
    "xlsx": (".xlsx", XLSX, lambda rep, title: export.to_xlsx(rep)),
    "csv": (".csv", "text/csv; charset=utf-8", lambda rep, title: export.to_csv(rep)),
    "json": (".json", "application/json", lambda rep, title: export.to_json(rep)),
    "summary": ("-summary.html", "text/html; charset=utf-8", export.to_summary_html),
}


def confirmations(rep: rpt.Report) -> list[dict]:
    """What the customer can still confirm: one item per (key, scope), with the saving it would unlock."""
    items: dict[tuple, dict] = {}
    for r in rep.rows:
        if not r.confirm_key or r.potential_saving is None or not r.potential_saving.amount:
            continue
        kind, sid = r.confirm_scope
        it = items.setdefault((r.confirm_key, kind, sid, r.upper_bound), {
            "key": r.confirm_key, "scope_kind": kind, "scope_id": sid, "upper_bound": r.upper_bound,
            "saving": Decimal(0), "rows": 0, "example": r.label})
        it["saving"] += r.potential_saving.amount
        it["rows"] += 1
    return [{**it, "saving": float(it["saving"])} for it in sorted(items.values(), key=lambda i: -i["saving"])]


def parse_multipart(headers, body: bytes) -> dict:
    msg = email.message_from_bytes(b"Content-Type: " + headers["Content-Type"].encode() + b"\r\n\r\n" + body,
                                   policy=email.policy.HTTP)
    out = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        out[name] = (part.get_filename(), part.get_payload(decode=True))
    return out


def make_handler(state: State):
    class H(BaseHTTPRequestHandler):
        def _send(self, code, body, ctype="application/json", extra=None):
            data = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _job(self, jid):
            j = state.jobs.get(jid)
            if j is None:
                self._send(404, {"error": "not found"})
            return j

        def do_GET(self):
            u = urlparse(self.path)
            p, q = u.path.rstrip("/"), parse_qs(u.query)
            parts = p.split("/")                      # ['', 'api', 'jobs', id, sub]
            if p == "/api/auth/me":
                return self._send(200, USER)
            if p == "/api/engine-settings":
                return self._send(200, {"default_engine": ENGINE, "allowed_engines": [ENGINE]})
            if p == "/api/user/preferences":
                return self._send(200, {"default_engine": ENGINE, "default_export_format": "html", "email_notifications": False})
            if p == "/api/bills/check":
                return self._send(200, {"exists": False})
            if p == "/api/regions":
                return self._send(200, {"regions": state.regions()})
            if p == "/api/parameters":
                return self._send(200, {"registry": {k: {"label": v.label, "unit": v.unit, "min": str(v.minimum), "max": str(v.maximum), "meaning": v.meaning}
                                                     for k, v in PARAMETER_REGISTRY.items()},
                                        "parameters": [{**v.__dict__, "value": str(v.value)} for v in parameter_store.load(PARAMETERS)]})
            if p == "/api/assertions":
                return self._send(200, {"assertions": [a.__dict__ for a in assertion_store.load(ASSERTIONS)]})
            if p == "/api/jobs":
                return self._send(200, [j.as_job() for j in sorted(state.jobs.values(), key=lambda j: j.created, reverse=True)])
            if len(parts) >= 4 and parts[2] == "jobs":
                j = self._job(parts[3])
                if j is None:
                    return
                sub = parts[4] if len(parts) > 4 else ""
                if sub == "":
                    return self._send(200, j.as_job())
                if sub == "progress":
                    return self._send(200, {"events": len(j.logs), "phase": j.phase, "phase_number": j.phase_n,
                                            "last_activity": _now(), "transcript_ok": True, "phase_durations": j.durations})
                if sub == "runs":
                    runs = [j.as_run()] if j.report else []
                    return self._send(200, {"runs": runs, "currency": {"currency": "USD", "symbol": "$", "fx_rate": 1.0,
                                            "aws_fx_rate": 1.0, "aws_cost_currency": "USD", "label": "USD", "source": "bill"}})
                if sub == "confirmations":
                    return self._send(200, {"items": confirmations(j.report) if j.report else []})
                if sub == "summary":
                    return self._send(200, j.summary, "text/markdown") if j.report else self._send(404, "")
                if sub == "logs":
                    return self._send(200, {"job_id": j.id, "stream": "pipeline", "available": True, "source": "engine",
                                            "total": len(j.logs), "offset": 0, "limit": 500, "entries": j.logs})
                if sub == "download":
                    if not j.report:
                        return self._send(404, {"error": "no report"})
                    fmt = (q.get("format") or ["html"])[0]
                    if fmt == "bill":                       # the uploaded file, byte for byte
                        name = "".join(c for c in Path(j.filename).name if c.isalnum() or c in "._- ") or "bill"
                        return self._send(200, j.path.read_bytes(), "application/octet-stream",
                                          {"Content-Disposition": f'attachment; filename="{name}"'})
                    if fmt == "csv" and (q.get("level") or [""])[0] != "line-item":
                        return self._send(200, export.totals_csv(j.report), "text/csv; charset=utf-8",
                                          {"Content-Disposition": f'attachment; filename="{j.id}-totals.csv"'})
                    if fmt in EXPORTS:
                        suffix, ctype, make = EXPORTS[fmt]
                        return self._send(200, make(j.report, j.prospect), ctype,
                                          {"Content-Disposition": f'attachment; filename="{j.id}{suffix}"'})
                    if fmt in ("md", "txt"):
                        return self._send(200, j.md, "text/plain; charset=utf-8", {"Content-Disposition": f'attachment; filename="{j.id}.txt"'})
                    return self._send(200, j.html, "text/html; charset=utf-8", {"Content-Disposition": f'attachment; filename="{j.id}.html"'})
                return self._send(200, [])
            if p.startswith("/api/"):                 # screens this engine has no counterpart for: empty, not invented
                return self._send(200, {"items": [], "tickets": [], "notifications": []} if "admin" in p else [])
            return self._send(404, {"error": "not found"})

        def do_PUT(self):
            n = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(n)
            self._send(200, {"default_engine": ENGINE, "default_export_format": "html", "email_notifications": False})

        def do_DELETE(self):
            parts = urlparse(self.path).path.rstrip("/").split("/")
            if len(parts) == 4 and parts[2] == "jobs":
                state.jobs.pop(parts[3], None)
            self._send(200, {"ok": True})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n)
            p = urlparse(self.path).path.rstrip("/")
            if p == "/api/jobs":
                try:
                    fields = parse_multipart(self.headers, body)
                    fname, data = fields["file"]
                except Exception:
                    return self._send(400, {"error": "expected a multipart upload with a 'file' field"})
                region = (fields.get("region") or (None, b""))[1].decode(errors="replace").strip()
                if region and region not in state.regions():
                    return self._send(400, {"error": f"no price list is loaded for region {region!r}"})
                jid = uuid.uuid4().hex[:12]
                folder = JOBS_DIR / jid
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / "input"                 # no extension on purpose: the router never uses it
                path.write_bytes(data)
                prospect = (fields.get("prospect_name") or (None, b""))[1].decode() or fname or "bill"
                job = Job(jid, prospect, fname or "", path, region)
                state.jobs[jid] = job
                threading.Thread(target=state.run_job, args=(job,), daemon=True).start()
                return self._send(200, {"id": jid})
            if p == "/api/parameters":                # a numeric assumption: validated against its domain before it is stored
                try:
                    d = json.loads(body or b"{}")
                    value = parameter_store.validate(PARAMETER_REGISTRY, d["key"], d["value"])
                    rec = parameter_store.ParameterValue(
                        key=d["key"], value=value, scope_kind=d.get("scope_kind", "all"), scope_id=d.get("scope_id", "*"),
                        evidence=d.get("evidence", ""), set_by=d.get("set_by", USER["email"]), set_at=d.get("set_at") or _now(),
                        expires_at=d.get("expires_at", ""))
                except (KeyError, ValueError, TypeError, ArithmeticError) as e:
                    return self._send(400, {"error": f"bad parameter: {e}"})
                with state.lock:
                    parameter_store.save(PARAMETERS, parameter_store.load(PARAMETERS) + [rec])
                return self._send(200, {"parameters": [{**v.__dict__, "value": str(v.value)} for v in parameter_store.load(PARAMETERS)]})
            if p == "/api/assertions":                # click-to-assert: one generic record (K3); re-run a job to apply it
                try:
                    d = json.loads(body or b"{}")
                    rec = assertion_store.Assertion(
                        key=d["key"], value=d.get("value"), scope_kind=d.get("scope_kind", "all"), scope_id=d.get("scope_id", "*"),
                        evidence=d.get("evidence", ""), asserted_by=d.get("asserted_by", USER["email"]),
                        asserted_at=d.get("asserted_at") or _now(), expires_at=d.get("expires_at", ""))
                except (KeyError, ValueError, TypeError) as e:
                    return self._send(400, {"error": f"bad assertion: {e}"})
                with state.lock:
                    assertion_store.add(ASSERTIONS, rec)
                return self._send(200, {"assertions": [a.__dict__ for a in assertion_store.load(ASSERTIONS)]})
            if p.endswith("/retry"):                  # re-run with the assertions as they stand now
                j = state.jobs.get(p.split("/")[3]) if len(p.split("/")) > 4 else None
                if j is not None and j.status not in ("pending", "running"):
                    j.status = "pending"          # set before the thread starts, so a poll never reads the old "done"
                    threading.Thread(target=state.run_job, args=(j,), daemon=True).start()
                return self._send(200, {"ok": True})
            if p.endswith("/cancel"):
                return self._send(200, {"ok": True})
            return self._send(404, {"error": "not supported by this engine"})

        def log_message(self, *a):
            pass
    return H


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--managed-db", help="managed-service snapshot (RDS, ElastiCache, OpenSearch); without it those lines pass through")
    ap.add_argument("--port", type=int, default=8080)
    a = ap.parse_args(argv)
    state = State(managed.load_combined(Path(safe_path(a.db)), Path(safe_path(a.managed_db)) if a.managed_db else None), load_anchors(pipeline.ANCHORS))
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(state))
    print(f"api on http://127.0.0.1:{a.port}/ (catalog {state.catalog.snapshot_id})", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
