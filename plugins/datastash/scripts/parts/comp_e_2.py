EV_EVALS, EV_VERSIONS = "Evals", "Eval versions"
EV_INSPECT_PASS = {"C": True, "I": False}  # Inspect's correct / incorrect marks; P (partial) and N count as not passed


def _ev_num(v):
    """A finite number from a result field (not a bool), or None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def _ev_hash(out):
    if out is None or out == "":
        return None
    text = out if isinstance(out, str) else json.dumps(out, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def _ev_record(case, passed, score, ms, tokens, cost, model, output):
    return {"case": ci_clean(case, 400), "passed": passed, "score": score, "ms": ms, "tokens": tokens, "cost": cost,
            "model": ci_clean(model, 200) if isinstance(model, str) else "", "output": output}


def _ev_promptfoo(doc):
    res = doc.get("results")
    rows = res.get("results") if isinstance(res, dict) else res
    out = []
    for i, r in enumerate(rows if isinstance(rows, list) else []):
        if not isinstance(r, dict):
            continue
        tc = r.get("testCase") if isinstance(r.get("testCase"), dict) else {}
        resp = r.get("response") if isinstance(r.get("response"), dict) else {}
        usage = resp.get("tokenUsage") if isinstance(resp.get("tokenUsage"), dict) else (
            r.get("tokenUsage") if isinstance(r.get("tokenUsage"), dict) else {})
        prov = r.get("provider")
        model = (prov.get("label") or prov.get("id")) if isinstance(prov, dict) else prov
        case = tc.get("description") or r.get("description") or f"test-{r.get('testIdx', i)}"
        out.append(_ev_record(case, r.get("success") if isinstance(r.get("success"), bool) else None, _ev_num(r.get("score")),
                              _ev_num(r.get("latencyMs")), _ev_num(usage.get("total")), _ev_num(r.get("cost")), model,
                              resp.get("output")))
    return out


def _ev_inspect(doc):
    ev = doc.get("eval") if isinstance(doc.get("eval"), dict) else {}
    model = ev.get("model") if isinstance(ev.get("model"), str) else ""
    out = []
    for s in doc.get("samples") if isinstance(doc.get("samples"), list) else []:
        if not isinstance(s, dict):
            continue
        scores = s.get("scores") if isinstance(s.get("scores"), dict) else {}
        first = next((v for v in scores.values() if isinstance(v, dict)), {})
        val = first.get("value")
        passed, score = None, _ev_num(val)
        if isinstance(val, str) and val in EV_INSPECT_PASS:
            passed, score = EV_INSPECT_PASS[val], (1.0 if EV_INSPECT_PASS[val] else 0.0)
        elif isinstance(val, str):
            passed, score = False, (0.5 if val == "P" else 0.0)
        elif isinstance(val, bool):
            passed, score = val, (1.0 if val else 0.0)
        usage = s.get("model_usage") if isinstance(s.get("model_usage"), dict) else {}
        tokens = sum(_ev_num(u.get("total_tokens")) or 0 for u in usage.values() if isinstance(u, dict)) or None
        t = _ev_num(s.get("total_time"))
        out.append(_ev_record(str(s.get("id", "")), passed, score, t * 1000 if t is not None else None, tokens, None, model,
                              (s.get("output") or {}).get("completion") if isinstance(s.get("output"), dict) else None))
    return out


def ev_parse(paths):
    """The case runs in the results files, as records; raises CiProblem with a plain reason. Only the fields the records
    keep are read (vars, prompts and expected answers are never looked at)."""
    recs = []
    for path in paths:
        name = os.path.basename(path)
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError as e:
            raise CiProblem(f"{name}: can't be read ({e.strerror or e})")
        doc = None
        if text.lstrip().startswith(("{", "[")):
            try:
                doc = json.loads(text)
            except ValueError:
                doc = None  # JSONL: one object per line
        if isinstance(doc, dict) and "samples" in doc and "eval" in doc:
            recs += _ev_inspect(doc)
            continue
        if isinstance(doc, dict) and "results" in doc:
            recs += _ev_promptfoo(doc)
            continue
        lines = doc if isinstance(doc, list) else None
        if lines is None:
            lines = []
            for n, line in enumerate(text.splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    lines.append(json.loads(line))
                except ValueError:
                    raise CiProblem(f"{name}: line {n} is not JSON (JSONL, promptfoo or Inspect JSON expected)")
        for r in lines:
            if not isinstance(r, dict):
                continue
            passed = next((r[k] for k in ("passed", "pass", "success") if isinstance(r.get(k), bool)), None)
            recs.append(_ev_record(r.get("case") or r.get("id") or r.get("name") or "", passed, _ev_num(r.get("score")),
                                   _ev_num(r.get("ms") if "ms" in r else r.get("latency_ms")), _ev_num(r.get("tokens")),
                                   _ev_num(r.get("cost")), r.get("model"), r.get("output")))
    return recs


def eval_report(paths, suite, version, model, prev, key, wb, pass_at=1.0, output_hash=True, now=None):
    """Send one eval run. Returns a summary dict; raises CiProblem with a plain reason."""
    now = time.time() if now is None else now
    recs = ev_parse(paths)
    cases = {}
    for r in recs:
        m = model or r["model"]
        if not r["case"]:
            raise CiProblem("a result has no case name (case, id or name)")
        if not m:
            raise CiProblem(f"no model for case {ci_clean(r['case'], 60)}: pass --model")
        passed = r["passed"] if r["passed"] is not None else (r["score"] is not None and r["score"] >= pass_at)
        c = cases.setdefault((r["case"], m), {"runs": 0, "passes": 0, "score_milli": 0, "ms": 0, "tokens": 0, "cost_micros": 0})
        c["runs"] += 1
        c["passes"] += 1 if passed else 0
        c["passed"] = passed
        score = r["score"] if r["score"] is not None else (1.0 if passed else 0.0)
        c["last_score"] = score
        c["score_milli"] += int(round(score * 1000))
        for f, v, mul in (("ms", r["ms"], 1), ("tokens", r["tokens"], 1), ("cost_micros", r["cost"], 1_000_000)):
            if v is not None and v >= 0:
                c[f] += int(round(v * mul))
        h = _ev_hash(r["output"]) if output_hash else None
        if h:
            c["output_hash"] = h
    if not cases:
        raise CiProblem("no eval results in " + ", ".join(os.path.basename(p) for p in paths))
    iso = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(now))
    ekey = lambda case, m, v: f"{suite} / {case} / {m} / {v}"  # noqa: E731
    vkey = lambda m, v: f"{suite} / {m} / {v}"  # noqa: E731
    client = CiClient(key, wb, time.time() + CI_WAIT_SECONDS)
    tag = "eval-report-" + secrets.token_hex(8)
    before = {}
    if prev:  # each case's passed at the version this one is compared with (a copy; the engine decides "worse")
        before = client.get(EV_EVALS, [ekey(c, m, prev) for c, m in sorted(cases)])
    rows = []
    for (case, m), c in sorted(cases.items()):
        r = {"key": ekey(case, m, version), "suite": suite, "case": case, "model": m, "version": version,
             "version_key": vkey(m, version), "runs": {"inc": c["runs"]}, "passes": {"inc": c["passes"]},
             "score_milli": {"inc": c["score_milli"]}, "last_score": c["last_score"], "passed": c["passed"],
             "ms_sum": {"inc": c["ms"]}, "tokens": {"inc": c["tokens"]}, "cost_micros": {"inc": c["cost_micros"]},
             "first_seen": {"min": iso}, "last_seen": {"max": iso}}
        p = (before.get(ekey(case, m, prev)) or {}).get("passed") if prev else None
        if isinstance(p, bool):
            r["prev_passed"] = p
        if c.get("output_hash"):
            r["output_hash"] = c["output_hash"]
        rows.append(r)
    client.upsert(EV_EVALS, rows, tag + "-e")
    models = sorted({m for _c, m in cases})
    vrows = []
    for m in models:
        v = {"key": vkey(m, version), "suite": suite, "model": m, "version": version, "first_seen": {"min": iso},
             "last_seen": {"max": iso}}
        if prev:
            v["prev_version"] = prev
        vrows.append(v)
    client.upsert(EV_VERSIONS, vrows, tag + "-v")
    return {"cases": len(cases), "runs": sum(c["runs"] for c in cases.values()),
            "passed": sum(1 for c in cases.values() if c["passed"]), "models": models,
            "compared": sum(1 for r in rows if "prev_passed" in r)}


def _ev_args(args):
    opts = {"paths": [], "suite": None, "version": None, "model": "", "vs": "", "pass_at": "1.0",
            "workbook": os.environ.get("DATASTASH_WORKBOOK_ID", ""), "output_hash": True}
    flags = {"--suite": "suite", "--version": "version", "--model": "model", "--vs": "vs", "--pass-at": "pass_at",
             "--workbook": "workbook"}
    it = iter(args)
    for a in it:
        if a in flags:
            v = next(it, None)
            if v is None:
                raise CiProblem(f"{a} needs a value. {EV_USAGE}")
            opts[flags[a]] = v
        elif a == "--no-output-hash":
            opts["output_hash"] = False
        elif a.startswith("--"):
            raise CiProblem(f"unknown option {ci_clean(a, 40)}. {EV_USAGE}")
        else:
            opts["paths"].append(a)
    if not opts["paths"]:
        raise CiProblem("name the results file(s). " + EV_USAGE)
    for k in ("suite", "version"):
        if not ci_clean(opts[k], 200):
            raise CiProblem(f"--{k} is missing. {EV_USAGE}")
    try:
        pass_at = float(opts["pass_at"])
    except (TypeError, ValueError):
        pass_at = float("nan")
    if not math.isfinite(pass_at):
        raise CiProblem("--pass-at takes a number (the score at which a case without a pass field passes)")
    if not CI_WB_RE.fullmatch(opts["workbook"].strip()):
        raise CiProblem("set DATASTASH_WORKBOOK_ID (or --workbook) to the agent workbook's id")
    return {"paths": opts["paths"], "suite": ci_clean(opts["suite"], 200), "version": ci_clean(opts["version"], 200),
            "model": ci_clean(opts["model"], 200), "vs": ci_clean(opts["vs"], 200), "pass_at": pass_at,
            "wb": opts["workbook"].strip().lower(), "output_hash": opts["output_hash"]}
