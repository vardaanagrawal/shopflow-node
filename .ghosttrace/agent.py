#!/usr/bin/env python3
"""
GhostTrace AI - change impact detective for pull requests.

Pipeline:
  1. Build an "Evidence Pack" from git + the repo (no AI involved).
  2. Let an AI agent investigate further using read-only tools (search, read, history).
  3. Post the final report as a PR comment.

Uses only the Python standard library, so the workflow needs no `pip install`.
"""
import collections
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

# ----------------------------------------------------------------------------
# Settings (all overridable with environment variables)
# ----------------------------------------------------------------------------

# Which AI service to use. "gemini" has a free tier; "anthropic" is paid but strongest.
PROVIDER = (os.environ.get("GHOSTTRACE_PROVIDER") or "anthropic").lower()
PRESETS = {
    # evidence = max characters of Evidence Pack, turns = max investigation steps
    "anthropic": {"key_env": "ANTHROPIC_API_KEY", "model": "claude-sonnet-5-5", "evidence": 150000, "turns": 15},
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "key_env": "GEMINI_API_KEY", "model": "gemini-3.5-flash-lite", "evidence": 60000, "turns": 10,
               "fallbacks": "gemini-3.8-flash"},  # tried next if the main model is overloaded/missing; more are auto-discovered
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "key_env": "OPENROUTER_API_KEY",
                   "model": "", "evidence": 40000, "turns": 8},   # set GHOSTTRACE_MODEL to a ':free' model id
    "ollama": {"base_url": "http://localhost:11434/v1", "key_env": None,
               "model": "llama3.2", "evidence": 30000, "turns": 8},
    # any other OpenAI-compatible service (Groq, Cerebras, ...): set GHOSTTRACE_BASE_URL, GHOSTTRACE_API_KEY, GHOSTTRACE_MODEL
    "openai-compatible": {"base_url": "", "key_env": "GHOSTTRACE_API_KEY", "model": "", "evidence": 40000, "turns": 8},
}
if PROVIDER not in PRESETS:
    raise SystemExit(f"[ghosttrace] Unknown GHOSTTRACE_PROVIDER '{PROVIDER}'. Use one of: {', '.join(PRESETS)}")
_P = PRESETS[PROVIDER]
BASE_URL = (os.environ.get("GHOSTTRACE_BASE_URL") or _P.get("base_url", "")).rstrip("/")
API_KEY = (os.environ.get(_P["key_env"], "") if _P["key_env"] else "none") or os.environ.get("GHOSTTRACE_API_KEY", "")
MODEL = os.environ.get("GHOSTTRACE_MODEL") or _P["model"]
# If the main model is overloaded (503) or missing (404), these are tried next, in order.
_fb = os.environ.get("GHOSTTRACE_FALLBACK_MODELS") or _P.get("fallbacks", "")   # comma-separated; "none" disables backups
_FALLBACKS = [] if _fb.strip().lower() == "none" else _fb.split(",")
MODELS = [MODEL] + [m.strip() for m in _FALLBACKS if m.strip() and m.strip() != MODEL]
_active = {"i": 0}  # index into MODELS; once we fall back we stay on that model for the rest of the run
RETRY_BASE_SECONDS = float(os.environ.get("GHOSTTRACE_RETRY_BASE_SECONDS") or 10)
HTTP_TIMEOUT = float(os.environ.get("GHOSTTRACE_HTTP_TIMEOUT") or 90)    # max seconds to wait for ONE AI answer
TIME_BUDGET = float(os.environ.get("GHOSTTRACE_TIME_BUDGET") or 600)     # max seconds for the whole AI investigation
START_TIME = time.time()
MAX_TURNS = int(os.environ.get("GHOSTTRACE_MAX_TURNS") or _P["turns"])
EVIDENCE_BUDGET = int(os.environ.get("GHOSTTRACE_EVIDENCE_CHARS") or _P["evidence"])
TOOL_RESULT_CAP = 12000 if PROVIDER == "anthropic" else 6000
ANTHROPIC_URL = (os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com").rstrip("/")
BASE_REF = os.environ.get("GHOSTTRACE_BASE_REF") or os.environ.get("GITHUB_BASE_REF") or "main"
FAIL_ON = os.environ.get("GHOSTTRACE_FAIL_ON", "").upper()  # e.g. HIGH or CRITICAL
REPO = os.environ.get("GITHUB_REPOSITORY", "")
PR_NUMBER = os.environ.get("PR_NUMBER", "")
GH_TOKEN = os.environ.get("GITHUB_TOKEN", "")
CONTEXT_DIR = ".ghosttrace/context"
MARKER = "<!-- ghosttrace-report -->"
RISK_ORDER = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]

REPO_ROOT = os.path.realpath(os.getcwd())


def log(msg):
    print(f"[ghosttrace] {msg}", flush=True)


def sh(args, cap=None):
    """Run a command, return stdout (and stderr if stdout is empty)."""
    r = subprocess.run(args, capture_output=True, text=True, errors="replace")
    out = r.stdout if r.stdout.strip() else r.stderr
    return out[:cap] if cap else out


# ----------------------------------------------------------------------------
# STEP 1: Evidence Pack (plain programming, no AI)
# ----------------------------------------------------------------------------
LOCKFILE_EXCLUDES = [
    ":(exclude)*-lock.json", ":(exclude)*.lock", ":(exclude)*.min.js",
    ":(exclude)*.map", ":(exclude)*.svg", ":(exclude)*.png", ":(exclude)*.jpg",
]

CHANGE_TYPE_RULES = [
    ("database migration", r"(migrat|schema|\.sql$|alembic|flyway|liquibase|prisma)"),
    ("dependency/library", r"(package\.json|requirements.*\.txt|pyproject\.toml|poetry\.lock|go\.mod|pom\.xml|build\.gradle|Gemfile|Cargo\.toml|package-lock|yarn\.lock)"),
    ("configuration", r"(\.env|config|settings|\.ya?ml$|\.toml$|\.ini$|\.properties$|\.json$)"),
    ("infrastructure/deploy", r"(Dockerfile|docker-compose|\.tf$|helm|k8s|kubernetes|\.github/workflows|Procfile)"),
    ("scheduled job", r"(cron|schedul|celery|beat|job|worker|task)"),
    ("API/contract", r"(api|route|controller|endpoint|serializer|schema|openapi|swagger|graphql|proto)"),
    ("tests", r"(test|spec)"),
]


def classify(path):
    kinds = [name for name, rx in CHANGE_TYPE_RULES if re.search(rx, path, re.I)]
    return kinds or ["application code"]


def get_changed_files():
    out = sh(["git", "diff", "--name-status", f"origin/{BASE_REF}...HEAD"])
    files = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            files.append((parts[0], parts[-1]))
    return files


def get_diff(cap=60000):
    return sh(["git", "diff", "-U4", f"origin/{BASE_REF}...HEAD", "--"] + ["."] + LOCKFILE_EXCLUDES, cap=cap)


NOISE_WORDS = set("""SELECT INSERT INTO VALUES UPDATE DELETE FROM WHERE LIMIT ORDER GROUP JOIN LEFT RIGHT
INNER OUTER CREATE TABLE ALTER DROP INDEX NULL NOT DEFAULT PRIMARY KEY TEXT INTEGER REAL AND SET ADD COLUMN
RENAME TRUE FALSE NONE CASCADE UNIQUE CONSTRAINT""".split())


def extract_symbols(diff, limit=12):
    """Pull out 'handles' (config keys, env vars, snake_case/camelCase names)
    from changed lines. These are used to find everything connected to the change."""
    counts = collections.Counter()
    for line in diff.splitlines():
        if not line or line[0] not in "+-" or line.startswith(("+++", "---")):
            continue
        for tok in re.findall(r"[A-Za-z_][A-Za-z0-9_.\-]{3,}", line[1:]):
            tok = tok.strip(".-")
            if len(tok) < 4 or tok.upper() in NOISE_WORDS:
                continue
            looks_specific = (
                "_" in tok or "." in tok or "-" in tok
                or re.search(r"[a-z][A-Z]", tok)
                or tok.isupper()
            )
            if looks_specific:
                counts[tok] += 1
    return [s for s, _ in counts.most_common(limit)]


def find_references(symbols, changed_paths, per_symbol=8):
    lines_out = []
    for sym in symbols:
        out = sh(["git", "grep", "-n", "-I", "-F", "-e", sym, "--", ".", ":(exclude).ghosttrace/*.py"])
        hits = [l for l in out.splitlines() if l.split(":", 1)[0] not in changed_paths]
        if hits:
            lines_out.append(f"### `{sym}` is also referenced in files NOT touched by this PR:")
            lines_out += [f"  {h[:200]}" for h in hits[:per_symbol]]
            if len(hits) > per_symbol:
                lines_out.append(f"  ... and {len(hits) - per_symbol} more")
    return "\n".join(lines_out) or "(no outside references found for extracted symbols)"


def co_change(changed_paths, commits=500, top=6):
    """Files that historically change in the same commits as the changed files."""
    out = sh(["git", "log", f"-n{commits}", "--name-only", "--pretty=format:@@%h"])
    pair = collections.defaultdict(collections.Counter)
    for block in out.split("@@")[1:]:
        files = [f for f in block.splitlines()[1:] if f.strip()]
        hit = [f for f in files if f in changed_paths]
        if not hit or len(files) > 40:  # ignore giant mechanical commits
            continue
        for c in hit:
            for f in files:
                if f not in changed_paths:
                    pair[c][f] += 1
    lines = []
    for c, ctr in pair.items():
        best = [(f, n) for f, n in ctr.most_common(top) if n >= 2]
        if best:
            lines.append(f"- `{c}` usually changes together with: " +
                         ", ".join(f"`{f}` ({n}x)" for f, n in best))
    return "\n".join(lines) or "(no strong co-change relationships found)"


def risky_history(changed_paths, n=15):
    args = ["git", "log", f"-n{n}", "--date=short", "--pretty=format:%h %ad %s",
            "-i", "-E", "--grep=fix|revert|hotfix|incident|outage|rollback|regression|broke"]
    args += ["--"] + list(changed_paths)[:30]
    return sh(args, cap=4000) or "(no fix/revert/incident-style commits touching these files)"


def runtime_surface(cap=5000):
    pats = r"(cron|schedule|@Scheduled|celery|beat|setInterval|node-cron|CronJob|rake_task|sidekiq|airflow)"
    out = sh(["git", "grep", "-n", "-I", "-i", "-E", pats, "--", ":(exclude)*.md", ":(exclude)*.lock", ":(exclude).ghosttrace/*.py"])
    infra = [f for f in sh(["git", "ls-files"]).splitlines()
             if re.search(r"(Dockerfile|docker-compose|\.tf$|helm|k8s|kubernetes|Procfile|crontab|\.github/workflows/)", f)]
    return ("Scheduled/background work mentions:\n" + "\n".join(out.splitlines()[:30])[:cap] +
            "\n\nInfrastructure & deploy files:\n" + "\n".join(infra[:40]))


def gh_api(method, path, data=None):
    if not (GH_TOKEN and REPO):
        return None
    req = urllib.request.Request(
        f"https://api.github.com{path}",
        data=json.dumps(data).encode() if data is not None else None,
        method=method,
        headers={"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json",
                 "User-Agent": "ghosttrace", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode() or "null")
    except Exception as e:  # noqa: BLE001
        log(f"GitHub API {method} {path} failed: {e}")
        return None


def past_incidents():
    seen, lines = set(), []
    for label in ["incident", "outage", "regression", "postmortem"]:
        res = gh_api("GET", f"/repos/{REPO}/issues?labels={label}&state=all&per_page=10") or []
        for i in res:
            if i["number"] in seen:
                continue
            seen.add(i["number"])
            body = (i.get("body") or "").replace("\n", " ")[:300]
            lines.append(f"- #{i['number']} [{label}] {i['title']} :: {body}")
    return "\n".join(lines[:25]) or "(no issues labelled incident/outage/regression/postmortem)"


def team_context(cap_each=12000):
    chunks = []
    if os.path.isdir(CONTEXT_DIR):
        for name in sorted(os.listdir(CONTEXT_DIR)):
            p = os.path.join(CONTEXT_DIR, name)
            if os.path.isfile(p):
                try:
                    chunks.append(f"#### {name}\n" + open(p, errors="replace").read()[:cap_each])
                except OSError:
                    pass
    return "\n\n".join(chunks) or "(no team context supplied in .ghosttrace/context/)"


def build_evidence_pack():
    files = get_changed_files()
    changed = {p for _, p in files}
    diff = get_diff(int(EVIDENCE_BUDGET * 0.4))
    symbols = extract_symbols(diff)
    log(f"{len(files)} changed files, symbols: {symbols}")
    parts = [
        "# EVIDENCE PACK",
        "## 1. Changed files (status, path, detected change type)",
        "\n".join(f"- {s} `{p}` -> {', '.join(classify(p))}" for s, p in files) or "(none)",
        "## 2. The diff",
        "```diff\n" + diff + "\n```",
        "## 3. Key symbols extracted from the change",
        ", ".join(f"`{s}`" for s in symbols) or "(none)",
        "## 4. Where those symbols are used elsewhere in the repo",
        find_references(symbols, changed)[: int(EVIDENCE_BUDGET * 0.15)],
        "## 5. Co-change history (hidden coupling)",
        co_change(changed),
        "## 6. Past fix/revert/incident-style commits on these files",
        risky_history(changed),
        "## 7. Past incidents (GitHub issues)",
        past_incidents()[: int(EVIDENCE_BUDGET * 0.1)],
        "## 8. Scheduled jobs, deploy & infrastructure surface",
        runtime_surface(max(1500, EVIDENCE_BUDGET // 20)),
        "## 9. Team-supplied context (telemetry notes, assumptions, postmortems)",
        team_context(max(2000, int(EVIDENCE_BUDGET * 0.1))),
    ]
    return "\n\n".join(parts)[:EVIDENCE_BUDGET]


# ----------------------------------------------------------------------------
# STEP 2: Agent tools (read-only). The AI calls these while investigating.
# ----------------------------------------------------------------------------
TOOLS = [
    {"name": "search_code",
     "description": "Search the whole repository (regex, case-insensitive) using git grep. Returns file:line:text.",
     "input_schema": {"type": "object", "properties": {
         "pattern": {"type": "string", "description": "Regex or plain text to find"},
         "path": {"type": "string", "description": "Optional folder or file glob to limit the search"}},
         "required": ["pattern"]}},
    {"name": "read_file",
     "description": "Read lines from a file in the repo (max 200 lines per call).",
     "input_schema": {"type": "object", "properties": {
         "path": {"type": "string"}, "start": {"type": "integer"}, "end": {"type": "integer"}},
         "required": ["path"]}},
    {"name": "list_files",
     "description": "List tracked files under a directory (use '.' for the root).",
     "input_schema": {"type": "object", "properties": {"directory": {"type": "string"}}, "required": ["directory"]}},
    {"name": "git_history",
     "description": "Show the recent commit history of a file or folder.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
]


def run_tool(name, args):
    try:
        if name == "search_code":
            cmd = ["git", "grep", "-n", "-I", "-i", "-E", args["pattern"]]
            if args.get("path"):
                cmd += ["--", args["path"]]
            lines = sh(cmd).splitlines()
            return "\n".join(l[:220] for l in lines[:60]) + (f"\n... ({len(lines)-60} more)" if len(lines) > 60 else "") or "no matches"
        if name == "read_file":
            real = os.path.realpath(args["path"])
            if not real.startswith(REPO_ROOT + os.sep) or not os.path.isfile(real):
                return "error: path must be a file inside the repository"
            start = max(1, int(args.get("start") or 1))
            end = min(int(args.get("end") or start + 149), start + 199)
            with open(real, errors="replace") as f:
                rows = f.read().splitlines()[start - 1:end]
            return "\n".join(f"{start + i}: {r[:300]}" for i, r in enumerate(rows)) or "(empty range)"
        if name == "list_files":
            d = args.get("directory") or "."
            files = sh(["git", "ls-files", "--", d]).splitlines()
            return "\n".join(files[:120]) + (f"\n... ({len(files)-120} more)" if len(files) > 120 else "") or "no files"
        if name == "git_history":
            return sh(["git", "log", "-n12", "--date=short", "--pretty=format:%h | %ad | %an | %s",
                       "--", args["path"]], cap=3000) or "no history"
    except Exception as e:  # noqa: BLE001
        return f"tool error: {e}"
    return "unknown tool"


# ----------------------------------------------------------------------------
# STEP 3: The AI agent loop
# ----------------------------------------------------------------------------
SYSTEM = """You are GhostTrace, a senior reliability engineer reviewing a pull request.
Your job: find HIDDEN and INDIRECT ways this change could cause bugs, outages, or incidents,
beyond what compilers, linters and unit tests would catch.

How to work:
- Start from the Evidence Pack, then INVESTIGATE with your tools (search_code, read_file,
  list_files, git_history) to follow leads. Verify before you claim.
- Trace chains: change -> component A -> component B -> user/business impact.
- Look for: nightly/scheduled jobs, other services or consumers of an API/DB field, environment
  differences (dev/staging/prod), default values, retries/timeouts, caches, data already stored,
  backward compatibility, deploy-order problems, library behaviour changes, and repeats of past incidents.
- Never invent files, lines or incidents. Every finding needs evidence you actually saw
  (file:line, commit hash, issue number, or team context). If it is a suspicion, say so.
- Be concrete and concise. Prefer 3-8 strong findings over many weak ones.

Write the final report in Markdown, in exactly this structure. The very first line must be:
RISK: LOW|MEDIUM|HIGH|CRITICAL

## Summary
2-4 plain-English sentences: what changed and the overall risk.

## Hidden failure paths
For each finding:
### <number>. <short title>  — Severity: X | Likelihood: X | Confidence: High/Medium/Low
**Failure path:** change -> A -> B -> impact
**Evidence:** bullet list with file:line / commit / issue references
**Why it could break:** plain explanation
**What to do:** concrete mitigation or check

## Similar past problems
Past incidents or fix commits relevant to this change (or say none found).

## Suggested tests & safeguards
Specific tests, monitoring, feature flags or rollout steps.

## What I could not verify
Honest list of blind spots (runtime behaviour, external systems, missing telemetry).
"""


def call_claude(messages, allow_tools=True):
    body = {"model": MODEL, "max_tokens": 6000, "system": SYSTEM, "messages": messages, "tools": TOOLS}
    if not allow_tools:
        body["tool_choice"] = {"type": "none"}
    data = json.dumps(body).encode()
    for attempt in range(4):
        req = urllib.request.Request(
            f"{ANTHROPIC_URL}/v1/messages", data=data,
            headers={"x-api-key": API_KEY, "anthropic-version": "2023-06-01",
                     "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:500]
            if e.code in (429, 500, 502, 503, 529) and attempt < 3:
                time.sleep(5 * (attempt + 1))
                continue
            raise RuntimeError(f"Anthropic API error {e.code}: {detail}")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise RuntimeError(f"Network error talking to Anthropic: {getattr(e, 'reason', e)}")
    raise RuntimeError("Anthropic API failed after retries")


def run_agent_anthropic(evidence):
    messages = [{"role": "user", "content":
                 evidence + "\n\n---\nInvestigate this pull request and produce the report."}]
    tool_calls = 0
    for turn in range(MAX_TURNS):
        last = turn == MAX_TURNS - 1
        resp = call_claude(messages, allow_tools=not last)
        content = resp["content"]
        messages.append({"role": "assistant", "content": content})
        if resp.get("stop_reason") != "tool_use":
            text = "".join(b.get("text", "") for b in content if b["type"] == "text")
            return text, tool_calls
        results = []
        for b in content:
            if b["type"] == "tool_use":
                tool_calls += 1
                log(f"tool: {b['name']} {json.dumps(b['input'])[:120]}")
                results.append({"type": "tool_result", "tool_use_id": b["id"],
                                "content": run_tool(b["name"], b["input"])[:TOOL_RESULT_CAP]})
        if last:
            results.append({"type": "text", "text": "Investigation budget used. Write the final report now."})
        messages.append({"role": "user", "content": results})
    return "RISK: MEDIUM\n\nGhostTrace ran out of investigation steps before finishing.", tool_calls


def openai_tools():
    """Same tools, described in the format OpenAI-compatible services expect."""
    return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                              "parameters": t["input_schema"]}} for t in TOOLS]


def _strip_signatures(messages):
    """Gemini 3 'thought signatures' only make sense for the model that produced them."""
    out = []
    for m in messages:
        if m.get("tool_calls"):
            m = dict(m)
            m["tool_calls"] = [{k: v for k, v in tc.items() if k != "extra_content"} for tc in m["tool_calls"]]
        out.append(m)
    return out


_discovered = {"done": False}


def extend_models_from_api():
    """Last resort: ask the service which models this key can use right now, and add the best
    free-tier-friendly Flash models (stable names only; 'lite' first because it has the biggest free quota)."""
    if _discovered["done"] or PROVIDER != "gemini" or _fb.strip().lower() == "none":
        return
    _discovered["done"] = True
    try:
        req = urllib.request.Request(f"{BASE_URL}/models", headers={"Authorization": f"Bearer {API_KEY}"})
        with urllib.request.urlopen(req, timeout=30) as r:
            items = json.loads(r.read().decode()).get("data", [])
    except Exception as e:  # noqa: BLE001
        log(f"Could not list available models: {e}")
        return
    cands = []
    for it in items:
        mid = str(it.get("id", "")).replace("models/", "")
        m = re.fullmatch(r"gemini-(\d+(?:\.\d+)?)-flash(-lite)?", mid)
        if m and mid not in MODELS:
            cands.append((m.group(2) is None, -float(m.group(1)), mid))
    new = [c[2] for c in sorted(cands)[:3]]
    if new:
        log(f"Discovered currently available models: {', '.join(new)}")
        MODELS.extend(new)


def check_deadline():
    if time.time() - START_TIME > TIME_BUDGET:
        raise RuntimeError(f"Gave up after {TIME_BUDGET:g}s: the AI service was too slow or unavailable")


def current_model():
    return MODELS[min(_active["i"], len(MODELS) - 1)]


def call_openai_compatible(messages, allow_tools=True):
    last_error = ""
    while _active["i"] < len(MODELS):
        model = MODELS[_active["i"]]
        msgs = messages if _active["i"] == 0 else _strip_signatures(messages)
        body = {"model": model, "messages": [{"role": "system", "content": SYSTEM}] + msgs,
                "max_tokens": 8000, "tools": openai_tools(),
                "tool_choice": "auto" if allow_tools else "none"}
        if os.environ.get("GHOSTTRACE_REASONING_EFFORT"):          # optional: low | medium | high
            body["reasoning_effort"] = os.environ["GHOSTTRACE_REASONING_EFFORT"]
        data = json.dumps(body).encode()
        silent = 0   # how many times this model gave no answer at all
        for attempt in range(5):
            check_deadline()
            req = urllib.request.Request(
                f"{BASE_URL}/chat/completions", data=data,
                headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
                    return json.loads(r.read().decode())
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:300]
                last_error = f"{model}: HTTP {e.code} {detail}"
                if e.code == 429 and re.search(r"per ?day|daily", detail, re.I):
                    break                                          # daily free quota used up: waiting won't help
                if e.code in (429, 500, 502, 503, 504, 529):      # busy/overloaded: wait and retry
                    if attempt < 4:
                        wait = min(60, RETRY_BASE_SECONDS * 2 ** attempt)
                        log(f"HTTP {e.code} from {model}; retrying in {wait:g}s")
                        time.sleep(wait)
                        continue
                    break                                          # give up on this model
                if e.code == 404:                                  # model name doesn't exist for this key
                    break
                raise RuntimeError(f"{PROVIDER} API error {e.code}: {detail}")
            except (TimeoutError, ConnectionError, urllib.error.URLError) as e:   # silence / dropped connection
                last_error = f"{model}: no answer ({getattr(e, 'reason', e)})"
                silent += 1
                if silent < 2:
                    log(f"{model} did not answer in time; retrying once")
                    time.sleep(min(60, RETRY_BASE_SECONDS))
                    continue
                break                                              # give up on this model
        log(f"{model} failed: {' '.join(last_error.split())[:230]}")
        _active["i"] += 1
        if _active["i"] >= len(MODELS):
            extend_models_from_api()
        if _active["i"] < len(MODELS):
            log(f"switching to backup model {MODELS[_active['i']]}")
    raise RuntimeError(f"All models failed ({', '.join(MODELS)}). Last error: {last_error}")


def run_agent_openai(evidence):
    """Same investigation loop as run_agent_anthropic, for OpenAI-compatible services (Gemini etc.)."""
    messages = [{"role": "user", "content":
                 evidence + "\n\n---\nInvestigate this pull request and produce the report."}]
    n_calls = 0
    for turn in range(MAX_TURNS):
        last = turn == MAX_TURNS - 1
        if last:
            messages.append({"role": "user", "content": "Investigation budget used. Write the final report now."})
        resp = call_openai_compatible(messages, allow_tools=not last)
        msg = resp["choices"][0]["message"]
        calls = msg.get("tool_calls") or []
        # Echo the assistant turn back with tool_calls untouched: Gemini 3 hides "thought signatures"
        # inside them and rejects the next request if they are missing.
        reply = {"role": "assistant", "content": msg.get("content") or ""}
        if calls:
            reply["tool_calls"] = calls
        messages.append(reply)
        if not calls:
            text = (msg.get("content") or "").strip()
            return text or "RISK: MEDIUM\n\n(The model returned an empty report.)", n_calls
        for tc in calls:
            n_calls += 1
            fn = tc.get("function", {})
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            log(f"tool: {fn.get('name')} {json.dumps(args)[:120]}")
            messages.append({"role": "tool", "tool_call_id": tc.get("id", ""),
                             "content": run_tool(fn.get("name", ""), args)[:TOOL_RESULT_CAP]})
    return "RISK: MEDIUM\n\nGhostTrace ran out of investigation steps before finishing.", n_calls


def run_agent(evidence):
    return run_agent_anthropic(evidence) if PROVIDER == "anthropic" else run_agent_openai(evidence)


# ----------------------------------------------------------------------------
# STEP 4: Publish the report
# ----------------------------------------------------------------------------
def post_comment(body):
    if not PR_NUMBER:
        return
    comments = gh_api("GET", f"/repos/{REPO}/issues/{PR_NUMBER}/comments?per_page=100") or []
    existing = next((c for c in comments if MARKER in (c.get("body") or "")), None)
    if existing:
        gh_api("PATCH", f"/repos/{REPO}/issues/comments/{existing['id']}", {"body": body})
    else:
        gh_api("POST", f"/repos/{REPO}/issues/{PR_NUMBER}/comments", {"body": body})


BASE_REF_HELP = (f"Cannot find 'origin/{BASE_REF}'. In GitHub Actions use 'fetch-depth: 0' on checkout. "
                 f"On your own computer run:  git update-ref refs/remotes/origin/{BASE_REF} {BASE_REF}")


def base_ref_exists():
    r = subprocess.run(["git", "rev-parse", "--verify", "-q", f"origin/{BASE_REF}"], capture_output=True)
    return r.returncode == 0


def main():
    if not API_KEY:
        log(f"No API key found for provider '{PROVIDER}' (secret missing, or PR from a fork). Skipping.")
        return 0
    if PROVIDER != "anthropic" and not BASE_URL:
        log("GHOSTTRACE_BASE_URL is required for this provider. Skipping.")
        return 0
    if PROVIDER == "gemini":
        log("Note: Gemini's free tier may use prompts to improve Google products. Avoid it for private/sensitive code.")
    if not base_ref_exists():
        log(BASE_REF_HELP)
        return 1
    if not get_changed_files():
        log(f"No file changes between origin/{BASE_REF} and HEAD. Nothing to analyze.")
        return 0
    log("Building evidence pack...")
    evidence = build_evidence_pack()
    log(f"Evidence pack size: {len(evidence)} chars. Starting agent ({PROVIDER}/{MODEL}, max {MAX_TURNS} steps)...")
    try:
        report, calls = run_agent(evidence)
    except Exception as e:  # noqa: BLE001 - any failure should end as a clear message, not a traceback
        log(f"ERROR: {e}")
        post_comment(f"{MARKER}\n# 👻 GhostTrace AI\n⚠️ GhostTrace could not finish this run: `{str(e)[:300]}`\n\n"
                     "This is usually a temporary AI-service problem. Re-run the job from the Actions tab "
                     "(\"Re-run all jobs\").")
        return 1

    m = re.search(r"RISK:\s*(LOW|MEDIUM|HIGH|CRITICAL)", report)
    risk = m.group(1) if m else "MEDIUM"
    body_text = re.sub(r"^\s*RISK:.*\n?", "", report, count=1).strip()
    icon = {"LOW": "🟢", "MEDIUM": "🟡", "HIGH": "🟠", "CRITICAL": "🔴"}[risk]
    comment = (f"{MARKER}\n# 👻 GhostTrace AI — Change Impact Report\n"
               f"**Overall risk: {icon} {risk}**\n\n{body_text}\n\n---\n"
               f"<sub>Investigated with {calls} tool calls using `{PROVIDER}/{current_model()}`. "
               f"AI-generated: verify findings against the cited evidence.</sub>")[:60000]

    open("ghosttrace-report.md", "w").write(comment)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        open(summary, "a").write(comment + "\n")
    post_comment(comment)
    log(f"Done. Risk={risk}")

    if FAIL_ON in RISK_ORDER and RISK_ORDER.index(risk) >= RISK_ORDER.index(FAIL_ON):
        log(f"Failing check: risk {risk} >= threshold {FAIL_ON}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())