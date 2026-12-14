# Policy Persona Simulator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Python CLI that has k AI personas (each with a fixed SOUL) vote on a bill, give opening statements, discuss for R rounds and vote again. Python then checks and analyzes the results and an AI writes up a report for the policy officer. The deliverables also include the course proposal (.docx), the PoC evidence and a GitHub repo.

**Architecture:** The code is a `policysim` package. Pure deterministic rules (`rules.py`) are kept apart from LLM I/O (`llm.py`, `transcript.py`), prompts (`prompts.py`) and orchestration (`simulation.py`, `report.py`, `cli.py`). Every LLM call goes through a `Transcript`, keyed by a stable call key, so a run can be resumed. Tests use a `FakeClient` and never touch the network.

**Tech Stack:** Python ≥3.12, uv, `openai` SDK (OpenAI-compatible endpoint), `pypdf`, `pyyaml`, `python-dotenv`, `pytest`, `python-docx` (proposal only), `@mermaid-js/mermaid-cli` via `npx` (flowchart PNG only).

**Spec:** `docs/superpowers/specs/2026-12-14-policy-persona-sim-design.md`

## Global Constraints

- All prompts, SOULs, speeches and reports are in Traditional Chinese (zh-TW).
- `k`: default 6, range 1–12. `R`: default 2, range 1–5. The CLI rejects anything outside these ranges.
- Speech limit: 500 characters as counted by Python `len()`. On a violation, re-ask at most 2 times, then truncate to 500 and flag it.
- Vote JSON: `score` is an integer 1–5 (1 = strongly oppose, 3 = neutral, 5 = strongly support the whole bill), `reason` is a string. Final votes add `changed_because`: `{"persuader_id": str, "argument": str}` or `null`. On invalid output, re-ask at most 2 times, then record an invalid vote.
- Invalid votes are excluded from statistics. If either vote of a persona is invalid, its Δ is "無法計算". Suspicious-citation votes still count, but they are flagged.
- Persona contradiction: `persuadability >= 4` and `|Δ| >= 3`.
- Sycophancy warning: `std0 > 0` and `(std0 - stdF) / std0 > 0.5`, using population std (`statistics.pstdev`).
- Rounds are simultaneous. In round r, each persona sees the bill, its own SOUL, its own vote 0, all opening statements and every speech from rounds 1..r-1. It never sees other personas' votes.
- LLM call count for a fresh run with no retries = `(R + 3) * k + 2` (persona generation 1 + vote0 k + openings k + R·k + final k + summary 1). `--souls` removes the generation call; retries add calls.
- SOULs never change during a run.
- No paid API. Settings come from `.env`: `OPENAI_BASE_URL`, `OPENAI_API_KEY`, `MODEL`, `CALL_DELAY` (seconds, default 3), `CONCURRENCY` (default 1), `MAX_BACKOFF_RETRIES` (default 5).
- Every report carries the disclaimer: 「本報告由 AI 模擬產生，不代表真實民意，僅供參考；決定權在承辦人。」
- Commits go through `ai-commit` after `git add <files>`. Never commit `.env`.

## Review Focus

1. The LLM wraps its vote JSON in prose or a ```json fence. `parse_vote` should extract the first JSON object and accept it, not count it as invalid. (Task 3)
2. Score format edge cases. `"4"` and `4.0` are accepted as 4. `4.5`, `0`, `6`, `true` and `"四"` are rejected. (Task 3)
3. `changed_because.persuader_id` names the voter itself or an unknown id. Either counts as a suspicious citation and is never a crash. (Task 4)
4. Persona generation returns the wrong number of personas or duplicate or non-ASCII ids. Take the first k, raise `ValueError` if there are fewer than k, slugify ids and dedupe them with a `-2` suffix. (Task 2 and Task 6)
5. A run stops mid-round (quota or Ctrl-C), possibly mid-retry or mid-write. `policysim resume` must replay every recorded attempt and re-issue only the missing ones, ignore a truncated last JSONL line, and give the same final outputs. (Task 5, Task 6 and Task 8)

---

### Task 1: Project scaffold, settings, bill loader

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env.example`, `policysim/__init__.py`, `policysim/config.py`, `policysim/bill.py`
- Test: `tests/test_bill.py`, `tests/test_config.py`

**Interfaces:**
- Produces:
  - `Settings` (frozen dataclass): `base_url: str`, `api_key: str`, `model: str`, `call_delay: float`, `concurrency: int`, `max_backoff_retries: int`
  - `load_settings(env: Mapping[str, str] | None = None) -> Settings`. It reads `os.environ` after `dotenv.load_dotenv()` when `env` is None. It raises `ValueError` naming the first missing variable among `OPENAI_BASE_URL` and `MODEL`. `OPENAI_API_KEY` defaults to `"not-needed"` for local LLMs.
  - `load_bill(path: str | Path) -> str`. `.pdf` goes through pypdf, with pages joined by `\n`. `.txt` and `.md` are read as UTF-8. Anything else raises `ValueError`, and a missing file raises `FileNotFoundError`. The result has the repeated header line `立法院第 11 屆…議案關係文書` removed and is stripped.

- [ ] **Step 1:** `uv init --package --name policysim --python 3.12` (or write `pyproject.toml` by hand) and add the deps `openai pypdf pyyaml python-dotenv`, plus the dev dep `pytest`. Add `[project.scripts] policysim = "policysim.cli:main"`. `.gitignore`: `.env`, `.venv/`, `__pycache__/`, `runs/`, `*.pyc`. `.env.example` lists the 6 env vars with the defaults above and an OpenRouter base URL `https://openrouter.ai/api/v1`.
- [ ] **Step 2: Write the failing tests**

```python
def test_load_bill_pdf_contains_core_clause():
    text = load_bill("data/bill_police_art8.pdf")
    assert "毒品唾液快篩" in text and "第八條" in text
    assert "議案關係文書" not in text.splitlines()[0]

def test_load_bill_txt(tmp_path):
    p = tmp_path / "b.txt"; p.write_text("草案內容", encoding="utf-8")
    assert load_bill(p) == "草案內容"

def test_load_bill_rejects_unknown_ext(tmp_path):
    p = tmp_path / "b.docx"; p.write_bytes(b"x")
    with pytest.raises(ValueError): load_bill(p)

def test_load_bill_missing():
    with pytest.raises(FileNotFoundError): load_bill("nope.pdf")

def test_settings_defaults():
    s = load_settings({"OPENAI_BASE_URL": "http://x/v1", "MODEL": "m"})
    assert (s.api_key, s.call_delay, s.concurrency, s.max_backoff_retries) == ("not-needed", 3.0, 1, 5)

def test_settings_missing_model():
    with pytest.raises(ValueError, match="MODEL"): load_settings({"OPENAI_BASE_URL": "http://x/v1"})
```

- [ ] **Step 3:** `uv run pytest tests/test_bill.py tests/test_config.py -v`. Expected: FAIL (import error).
- [ ] **Step 4:** Implement `config.py` and `bill.py` as specified.
- [ ] **Step 5:** Run the same command. Expected: 6 passed.
- [ ] **Step 6:** `git add pyproject.toml uv.lock .gitignore .env.example policysim tests && ai-commit`

### Task 2: Persona and SOUL files

**Files:**
- Create: `policysim/persona.py`
- Test: `tests/test_persona.py`

**Interfaces:**
- Produces:
  - `Persona` (frozen dataclass): `id: str`, `name: str`, `background: str`, `interests: str`, `values: str`, `red_lines: str`, `persuadability: int` (1–5), `knowledge: str`, `speaking_style: str`, `notes: str = ""` (the Markdown body)
  - `Persona.to_markdown() -> str`: YAML frontmatter holding every field except `notes`, then the body
  - `Persona.from_markdown(text: str) -> Persona`: raises `ValueError` on missing fields or a persuadability outside 1–5
  - `slugify_id(raw: str) -> str`: lowercases ASCII letters, digits and `-`, collapses everything else to `-`, falls back to `"persona"` when empty
  - `dedupe_ids(personas: list[Persona]) -> list[Persona]`: on a repeated id, appends `-2`, `-3` and so on
  - `write_souls(personas, dir: Path) -> None` writes `dir/<id>.md`. `load_souls(dir: Path) -> list[Persona]` returns them sorted by id. It raises `ValueError` on an empty dir, on duplicate ids (naming both files) and on an id that is not `slugify_id(id)`.
  - `souls_digest(dir: Path) -> str`: sha256 over the sorted `(filename, bytes)` pairs
  - `REVIEW_CHECKLIST: str`: the fixed zh-TW checklist printed at the review pause. It must include 刻板印象, 資訊程度是否符合身分, 是否漏掉受影響族群（例如依處方服藥者）, 說服門檻是否合理.

- [ ] **Step 1: Write the failing tests**

```python
def test_roundtrip(tmp_path):
    p = Persona(id="rx-patient", name="依處方服用安眠藥的上班族", background="35 歲…", interests="…",
                values="…", red_lines="…", persuadability=3, knowledge="只看過新聞", speaking_style="直接", notes="補充")
    write_souls([p], tmp_path)
    assert load_souls(tmp_path) == [p]

def test_bad_persuadability():
    md = Persona(id="a", name="a", background="", interests="", values="", red_lines="",
                 persuadability=3, knowledge="", speaking_style="").to_markdown().replace("persuadability: 3", "persuadability: 9")
    with pytest.raises(ValueError): Persona.from_markdown(md)

def test_slugify_and_dedupe():
    assert slugify_id("Taxi Driver!") == "taxi-driver"
    assert slugify_id("計程車司機") == "persona"
    ps = [Persona(id="x", name=str(i), background="", interests="", values="", red_lines="",
                  persuadability=1, knowledge="", speaking_style="") for i in range(3)]
    assert [p.id for p in dedupe_ids(ps)] == ["x", "x-2", "x-3"]

def test_load_empty_dir(tmp_path):
    with pytest.raises(ValueError): load_souls(tmp_path)

def test_load_duplicate_ids(tmp_path):
    p = make_persona(id="a")  # helper
    (tmp_path/"a.md").write_text(p.to_markdown(), encoding="utf-8")
    (tmp_path/"b.md").write_text(p.to_markdown(), encoding="utf-8")
    with pytest.raises(ValueError, match="a"): load_souls(tmp_path)
```

- [ ] **Step 2:** `uv run pytest tests/test_persona.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `persona.py` (with `yaml.safe_load` and `yaml.safe_dump(allow_unicode=True, sort_keys=False)`).
- [ ] **Step 4:** Run the same command. Expected: 4 passed.
- [ ] **Step 5:** `git add policysim/persona.py tests/test_persona.py && ai-commit`

### Task 3: Rules for parsing votes and the speech limit

**Files:**
- Create: `policysim/rules.py`
- Test: `tests/test_rules_parse.py`

**Interfaces:**
- Produces:
  - `SPEECH_LIMIT = 500`
  - `Citation` (frozen dataclass): `persuader_id: str`, `argument: str`
  - `Vote` (frozen dataclass): `score: int`, `reason: str`, `changed_because: Citation | None = None`
  - `class VoteParseError(ValueError)`
  - `parse_vote(text: str, *, final: bool) -> Vote`. It extracts the first `{...}` JSON object, whether it sits in a fence or is surrounded by prose. Without `final`, a `changed_because` key is ignored. With `final`, the `changed_because` key is required (missing → `VoteParseError`); its value is `null` or an object holding non-empty string `persuader_id` and `argument`. Score rules come from Review Focus #2. It raises `VoteParseError` with a zh-TW message that later goes back to the model in the retry prompt.
  - `check_speech(text: str) -> bool`: `len(text.strip()) <= SPEECH_LIMIT`
  - `truncate_speech(text: str) -> str`: `text.strip()[:SPEECH_LIMIT]`

- [ ] **Step 1: Write the failing tests**

```python
def test_parse_plain():
    assert parse_vote('{"score": 2, "reason": "侵犯隱私"}', final=False) == Vote(2, "侵犯隱私")

def test_parse_fenced_with_prose():
    t = '好的，以下是我的投票：\n```json\n{"score": "4", "reason": "r"}\n```'
    assert parse_vote(t, final=False).score == 4

@pytest.mark.parametrize("s", [4.0, "4"])
def test_score_accepts_intlike(s):
    assert parse_vote(json.dumps({"score": s, "reason": "r"}), final=False).score == 4

@pytest.mark.parametrize("s", [4.5, 0, 6, True, "四", None])
def test_score_rejects(s):
    with pytest.raises(VoteParseError): parse_vote(json.dumps({"score": s, "reason": "r"}), final=False)

def test_final_with_citation():
    v = parse_vote('{"score":3,"reason":"r","changed_because":{"persuader_id":"cop","argument":"快篩只是初篩"}}', final=True)
    assert v.changed_because == Citation("cop", "快篩只是初篩")

def test_final_requires_changed_because_key():
    with pytest.raises(VoteParseError): parse_vote('{"score":3,"reason":"r"}', final=True)
    assert parse_vote('{"score":3,"reason":"r","changed_because":null}', final=True).changed_because is None

def test_final_bad_citation_shape():
    with pytest.raises(VoteParseError):
        parse_vote('{"score":3,"reason":"r","changed_because":{"persuader_id":""}}', final=True)

def test_no_json():
    with pytest.raises(VoteParseError): parse_vote("我投 3 分", final=False)

def test_speech_limit():
    assert check_speech("字" * 500) and not check_speech("字" * 501)
    assert truncate_speech("字" * 600) == "字" * 500
```

- [ ] **Step 2:** `uv run pytest tests/test_rules_parse.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. To pull the first object out of surrounding text, scan with `json.JSONDecoder().raw_decode` starting at each `{`. Reject `bool` before the int check.
- [ ] **Step 4:** Run the same command. Expected: all pass.
- [ ] **Step 5:** `git add policysim/rules.py tests/test_rules_parse.py && ai-commit`

### Task 4: Rules for statistics, citations, contradictions and sycophancy

**Files:**
- Modify: `policysim/rules.py`
- Test: `tests/test_rules_analysis.py`

**Interfaces:**
- Consumes: `Vote` and `Citation` (Task 3), `Persona` (Task 2)
- Produces:
  - `CITATION_THRESHOLD = 0.5`, `CONTRADICTION_PERSUADABILITY = 4`, `CONTRADICTION_DELTA = 3`, `SYCOPHANCY_DROP = 0.5`
  - `VoteStats` (frozen dataclass): `n: int`, `mean: float | None`, `std: float | None`, `distribution: dict[int, int]` (keys 1–5 always present)
  - `vote_stats(scores: list[int]) -> VoteStats`: with n=0, mean and std are None
  - `bigram_overlap(argument: str, source: str) -> float`: strips whitespace and punctuation (any char where `unicodedata.category(c)[0]` is `P`, `Z` or `S`), then returns the fraction of the argument's distinct character bigrams found among the source's bigrams. An argument with fewer than 2 chars left returns 0.0.
  - `check_citation(voter_id: str, citation: Citation, speeches_by_id: dict[str, list[str]]) -> str | None`. It returns None when the citation is fine, otherwise a zh-TW reason: unknown id → `"引用的角色不存在"`, self → `"引用自己"`, overlap < threshold → `"論點與該角色發言不符"`. The source text is all of the persuader's speeches joined.
  - `is_contradiction(persona: Persona, delta: int | None) -> bool`
  - `sycophancy_warning(std0: float | None, std_final: float | None) -> bool`

- [ ] **Step 1: Write the failing tests**

```python
def test_vote_stats():
    s = vote_stats([1, 5, 3])
    assert (s.n, s.mean, round(s.std, 4), s.distribution) == (3, 3.0, 1.633, {1:1,2:0,3:1,4:0,5:1})
    assert vote_stats([]).mean is None

def test_citation_ok_and_failures():
    sp = {"cop": ["唾液快篩只是初步篩檢，陽性還要送驗確認"], "me": ["…"]}
    assert check_citation("me", Citation("cop", "快篩只是初步篩檢，還要送驗"), sp) is None
    assert check_citation("me", Citation("ghost", "x"), sp) == "引用的角色不存在"
    assert check_citation("me", Citation("me", "x"), sp) == "引用自己"
    assert check_citation("me", Citation("cop", "政府應該發放補助金"), sp) == "論點與該角色發言不符"

def test_contradiction():
    stubborn = make_persona(persuadability=4)   # helper in the test module
    assert is_contradiction(stubborn, -3) and not is_contradiction(stubborn, 2)
    assert not is_contradiction(make_persona(persuadability=3), 4)
    assert not is_contradiction(stubborn, None)

def test_sycophancy():
    assert sycophancy_warning(1.6, 0.7) and not sycophancy_warning(1.6, 0.9)
    assert not sycophancy_warning(0.0, 0.0) and not sycophancy_warning(None, 1.0)
```

- [ ] **Step 2:** `uv run pytest tests/test_rules_analysis.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement in `rules.py`.
- [ ] **Step 4:** `uv run pytest -v`. Expected: all pass.
- [ ] **Step 5:** `git add policysim/rules.py tests/test_rules_analysis.py && ai-commit`

### Task 5: LLM client and resumable transcript

**Files:**
- Create: `policysim/llm.py`, `policysim/transcript.py`
- Test: `tests/test_transcript.py`, `tests/test_llm.py`, `tests/fakes.py`

**Interfaces:**
- Consumes: `Settings` (Task 1)
- Produces:
  - `class LLMClient(Protocol)`: `complete(self, messages: list[dict[str, str]]) -> str`
  - `OpenAIClient(settings: Settings)`: uses `openai.OpenAI(base_url, api_key, max_retries=0)` (the SDK's own retries are off, so all retrying goes through this wrapper) and `chat.completions.create(model=…, messages=…, temperature=0.8)`. A process-wide lock guards only the scheduling of call starts: under the lock it computes `start = max(now, last_start + call_delay)`, stores it as `last_start` and releases, then sleeps until `start` and makes the network call outside the lock, so parallel phases are not serialized. Every backoff retry goes through the same gate. On `openai.RateLimitError`, `APIConnectionError`, `APIStatusError` with status ≥500, or an empty content, it retries with exponential backoff `call_delay * 2**attempt` up to `max_backoff_retries`, then raises `LLMError`.
  - `class LLMError(RuntimeError)`
  - `Transcript(path: Path)`: one JSONL row per **LLM response attempt**. On init it loads existing rows. A last line that fails `json.loads` is dropped (a partial write) and the file is rewritten without it; a bad line anywhere else raises `ValueError`.
    - `attempt(key: str, n: int) -> dict | None`: the recorded row for attempt n (0-based) of a step
    - `record_attempt(key: str, n: int, *, messages: list[dict], output: str) -> dict`: appends `{type:"attempt", key, n, messages, output, model, ts}` (`ensure_ascii=False`), then flush and `os.fsync`. Thread-safe via a lock.
    - `done(key: str) -> dict | None` / `record_done(key: str, *, output: str, flags: list[str]) -> dict`: a `{type:"done", key, output, flags}` row marking the accepted (or final, flagged) result of a step
    - `call_step(client, key: str, messages: list[dict], validate: Callable[[str], str | None]) -> tuple[str, int]`: the replay/retry loop shared by all steps. For n in 0..2 it uses `attempt(key, n)` if recorded, otherwise calls the client and records the attempt. `validate` returns None if the output is OK, else an error that is appended (as `prompts.retry_message`) before the next attempt. It returns `(last_output, attempts_used)`; the caller decides flags and calls `record_done`. If `done(key)` exists it returns immediately with no calls.
    - `model: str` attribute, set by the caller
  - `tests/fakes.py`: `FakeClient(responder: Callable[[list[dict]], str])`, which records `calls: list[list[dict]]`

- [ ] **Step 1: Write the failing tests**

```python
def test_transcript_persists_and_reloads(tmp_path):
    t = Transcript(tmp_path / "t.jsonl"); t.model = "m"
    t.record_attempt("vote0:a", 0, messages=[{"role":"user","content":"q"}], output="o")
    t.record_done("vote0:a", output="o", flags=[])
    t2 = Transcript(tmp_path / "t.jsonl")
    assert t2.attempt("vote0:a", 0)["output"] == "o" and t2.done("vote0:a")["output"] == "o" and t2.done("x") is None

def test_transcript_drops_partial_last_line(tmp_path):
    p = tmp_path / "t.jsonl"; t = Transcript(p); t.model = "m"
    t.record_attempt("k", 0, messages=[], output="毒駕")
    with p.open("a", encoding="utf-8") as f: f.write('{"type": "att')
    t2 = Transcript(p)
    assert t2.attempt("k", 0)["output"] == "毒駕" and p.read_text(encoding="utf-8").count("\n") == 1

def test_call_step_replays_recorded_attempts(tmp_path):
    # record attempt 0 (invalid) by hand, no done row; call_step with a FakeClient returning valid output
    # → FakeClient called once (attempt 1 only), retry message for attempt 0's error included in its messages

def test_openai_client_retries_then_succeeds(monkeypatch):
    # patch client.chat.completions.create to raise RateLimitError once, then return "ok"
    # set call_delay=0; assert result == "ok" and create was called twice
```

- [ ] **Step 2:** `uv run pytest tests/test_transcript.py tests/test_llm.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. In the retry test, build `RateLimitError` with `httpx.Response(429, request=httpx.Request("POST","http://x"))`.
- [ ] **Step 4:** Run the same command. Expected: pass.
- [ ] **Step 5:** `git add policysim/llm.py policysim/transcript.py tests && ai-commit`

### Task 6: Prompts and simulation orchestrator

**Files:**
- Create: `policysim/prompts.py`, `policysim/simulation.py`
- Test: `tests/test_simulation.py`

**Interfaces:**
- Consumes: `Persona`, `slugify_id`, `dedupe_ids` (Task 2); `parse_vote`, `VoteParseError`, `check_speech`, `truncate_speech`, `Vote` (Task 3); `LLMClient`, `Transcript` (Task 5)
- Produces:
  - `prompts.py`: each builder returns `list[dict]` messages (a system message carrying the role, then a user message)
    - `persona_generation(bill: str, k: int) -> list[dict]`: asks for a JSON array of exactly k objects with the Persona fields, in English kebab-case `id`s. It must cover directly affected people, enforcers, advocates and at least one easily overlooked group, and the knowledge level must vary by role.
    - `vote(bill, persona, *, final: bool, history: str | None, own_vote0: Vote | None) -> list[dict]`: states the 1–5 meaning and the exact JSON schema. A final vote explains `changed_because` (must name another persona's id and their argument, or null if the score did not change).
    - `opening(bill, persona, own_vote0) -> list[dict]` and `discussion(bill, persona, own_vote0, history: str, round_no: int) -> list[dict]`: in character, keep to the SOUL's knowledge level and style, ≤500 字, may address others by id
    - `retry_message(error: str) -> dict`: a user message asking for a corrected answer
    - The system message holds the persona's full SOUL (`persona.to_markdown()`)
  - `format_history(personas, openings: dict[str,str], rounds: list[dict[str,str]]) -> str`: blocks of the form `【開場】<id>（<name>）：…` then `【第 r 回合】…`
  - `SimResult` (dataclass): `personas: list[Persona]`, `vote0: dict[str, Vote | None]`, `openings: dict[str, str]`, `rounds: list[dict[str, str]]`, `final: dict[str, Vote | None]`, `flags: list[tuple[str, str]]` (call key and flag, e.g. `("round1:cop","truncated")`, `("vote0:x","invalid")`)
  - `generate_personas(client, transcript, bill: str, k: int) -> list[Persona]`: call key `"personas"`. It parses the JSON array, maps through slugify and dedupe, and takes the first k. It raises `ValueError` if fewer than k arrive or the JSON is malformed after 2 retries.
  - `run_simulation(client, transcript, bill: str, personas: list[Persona], R: int, concurrency: int = 1) -> SimResult`: step keys `vote0:<id>`, `open:<id>`, `round<r>:<id>` (r = 1..R), `final:<id>`, each run through `Transcript.call_step`. Phases run in order: vote0, then openings, then each round, then final. Within a phase, steps are independent and go to a `ThreadPoolExecutor(concurrency)`. Retry and flag rules follow Global Constraints. `opening` and `discussion` prompts tell the persona not to state its numeric score.

- [ ] **Step 1: Write the failing tests.** The test module has a `responder` that reads the last user message: for persona generation it returns a JSON array, for votes it returns valid JSON, for speeches it returns short text.

```python
def test_call_count_matches_formula(tmp_path):
    fake = FakeClient(responder); t = Transcript(tmp_path/"t.jsonl"); t.model="fake"
    ps = generate_personas(fake, t, BILL, k=3)
    run_simulation(fake, t, BILL, ps, R=2)
    assert len(fake.calls) == 1 + (2 + 3) * 3   # summary call is added in Task 7: total (R+3)k+2

def test_simultaneous_round_does_not_see_same_round(tmp_path):
    # in round 2, no persona's prompt may contain another persona's round-2 text
    # (the responder tags speeches like "R2-<id>")

def test_other_votes_never_shown(tmp_path):
    # no discussion or final prompt contains another persona's vote0 reason string

def test_overlong_speech_retried_then_truncated(tmp_path):
    # responder always returns "字"*600 for persona "a"'s openings → 3 calls for open:a, output 500 chars, flag ("open:a","truncated")

def test_invalid_vote_after_retries(tmp_path):
    # responder returns "no json" for vote0:b → 3 calls, result.vote0["b"] is None, flag ("vote0:b","invalid")

def test_resume_skips_recorded_calls(tmp_path):
    # run once with a responder that raises LLMError on the first round2 call; catch it
    # re-run with a working FakeClient on the same transcript → only missing round2 and final calls are made
    # outputs for recorded keys identical

def test_generate_personas_wrong_count_and_dupes(tmp_path):
    # responder returns 5 personas, 2 sharing id "driver", with k=4 → 4 personas, ids unique, "driver-2" present
    # responder returns 2 personas with k=4 → ValueError

def test_retry_attempts_all_recorded(tmp_path):
    # overlong speech for open:a → transcript has attempt rows n=0,1,2 and one done row with flags ["truncated"]
```

- [ ] **Step 2:** `uv run pytest tests/test_simulation.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `prompts.py` and `simulation.py`. Write each prompt in zh-TW.
- [ ] **Step 4:** `uv run pytest -v`. Expected: all pass.
- [ ] **Step 5:** `git add policysim/prompts.py policysim/simulation.py tests/test_simulation.py && ai-commit`

### Task 7: Analysis, AI summary, report

**Files:**
- Create: `policysim/report.py`
- Test: `tests/test_report.py`

**Interfaces:**
- Consumes: `SimResult` (Task 6), the Task 4 rules, `prompts`, `Transcript`, `LLMClient`
- Produces:
  - `PersonaOutcome` (dataclass): `persona: Persona`, `score0: int | None`, `score_final: int | None`, `delta: int | None`, `citation_issue: str | None`, `contradiction: bool`
  - `Analysis` (dataclass): `outcomes: list[PersonaOutcome]`, `stats0: VoteStats`, `stats_final: VoteStats`, `sycophancy: bool`, `flags: list[tuple[str,str]]`
  - `analyze(result: SimResult) -> Analysis`. Citations are checked only when `delta` is non-zero and not None. If `delta != 0` and `changed_because` is None, `citation_issue = "改票但未說明理由"`. If `delta == 0` and `changed_because` is not None, `citation_issue = "未改票卻填寫改票理由"`. The speeches used for citation checks are each persona's opening plus all round speeches.
  - `write_votes_csv(analysis, path: Path) -> None`. Columns: `id,name,persuadability,score0,score_final,delta,citation_issue,contradiction`. `delta` is written as `無法計算` when None. Encoding is `utf-8-sig`, so Excel opens it correctly.
  - `prompts.summary(bill, personas, history: str, analysis_text: str) -> list[dict]`: asks for exactly these four `##` sections: `## 各方立場摘要`, `## 衝突點`, `## 被忽略或聲音最小的族群`, `## 修正方向`
  - `REQUIRED_SUMMARY_SECTIONS = ["## 各方立場摘要", "## 衝突點", "## 被忽略或聲音最小的族群", "## 修正方向"]`
  - `summarize(client, transcript, bill, result, analysis) -> tuple[str, list[str]]`: step key `"summary"` via `call_step`, validated by `missing_sections(md) -> list[str]` (re-ask at most 2 times). It returns the markdown and the still-missing headings; each missing heading is appended as `<heading>\n（AI 未產生此段）` and listed as a warning.
  - `render_report(*, bill_title: str, meta: dict, analysis: Analysis, summary_md: str, summary_missing: list[str]) -> str`. Python, not the model, inserts the `修正方向` notice line directly under the `## 修正方向` heading. Order: title → `## ⚠️ 警告` (sycophancy, then suspicious citations, contradictions, invalid votes and truncations, or `無` when nothing is flagged) → `## SOUL 確認狀態` (`meta["souls_review"]` ∈ {`人工確認`, `已跳過（--yes）`, `使用既有 SOUL（--souls）`}) → `## 參數` (k, R, model) → `## 投票統計` (table of n, mean, std and the 1–5 distribution for vote 0 and the final vote, plus the per-persona table) → summary_md, with `## 修正方向` prefixed by the line `> AI 產生，僅供參考，決定權在承辦人。` → `## 限制聲明` with the Global disclaimer

- [ ] **Step 1: Write the failing tests**

```python
def test_analyze_flags(tmp_path):
    # build SimResult by hand: persona "cop"(persuadability 4) 1→4 citing "rx" with an argument copied from rx's speech;
    # "rx" 2→2; "drv" vote0 None
    a = analyze(result)
    cop = outcome(a, "cop")
    assert cop.delta == 3 and cop.citation_issue is None and cop.contradiction
    assert outcome(a, "drv").delta is None
    assert a.stats0.n == 2

def test_changed_without_reason():
    # delta != 0 and changed_because None → citation_issue == "改票但未說明理由"

def test_votes_csv(tmp_path):
    write_votes_csv(a, tmp_path/"v.csv")
    raw = (tmp_path/"v.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and "無法計算" in raw.decode("utf-8-sig")

def test_render_report_sections():
    md = render_report(bill_title="警察職權行使法第八條", meta={"k":3,"R":2,"model":"m","souls_review":"已跳過（--yes）"},
                       analysis=a, summary_md="## 各方立場摘要\n…\n## 衝突點\n…\n## 被忽略或聲音最小的族群\n…\n## 修正方向\n…")
    for h in ["## ⚠️ 警告", "## SOUL 確認狀態", "## 投票統計", "## 修正方向", "## 限制聲明"]:
        assert h in md
    assert md.index("## ⚠️ 警告") < md.index("## 投票統計") < md.index("## 限制聲明")
    assert "AI 產生，僅供參考，決定權在承辦人。" in md and "已跳過（--yes）" in md
    assert "不代表真實民意" in md

def test_summary_missing_section_is_filled(tmp_path):
    # FakeClient always returns a summary without "## 修正方向" → 3 calls; returned md contains "## 修正方向\n（AI 未產生此段）"
    # render_report output lists "## 修正方向" under 警告 and still carries the notice line
```

- [ ] **Step 2:** `uv run pytest tests/test_report.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `uv run pytest -v`. Expected: all pass.
- [ ] **Step 5:** `git add policysim/report.py policysim/prompts.py tests/test_report.py && ai-commit`

### Task 8: CLI

**Files:**
- Create: `policysim/cli.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: everything above
- Produces: `main(argv: list[str] | None = None, *, client: LLMClient | None = None, model: str | None = None, input_fn=input) -> int`. `model` is the model name recorded and checked on resume: it defaults to `load_settings().model`, or to `"fake"` when `client` is injected and `model` is None.
  - Usage: `policysim run <bill> [-k 6] [-R 2] [--yes] [--souls DIR] [--out runs]` and `policysim resume <RUN_DIR> [--yes]`
  - New run: the run dir is `<out>/<YYYYmmdd-HHMMSS>/`. It copies the bill text to `run_dir/bill.txt` and writes `meta.json` (`bill_path`, `bill_sha256`, `k_requested`, `R`, `model`, `stage`, `souls_review`, `souls_sha256`, `k_actual`, `started_at`), rewriting it at every stage change.
  - Stages: `new` → `generated` (SOULs written to `run_dir/souls/`) → `reviewed` → `done`. Without `--souls`: generate (step key `personas`), write SOULs, set `generated`, print paths and `REVIEW_CHECKLIST`, and wait on `input_fn("編輯完成後按 Enter 繼續…")` unless `--yes`. Then load them with `load_souls` (errors → exit 2 with the message), check `1 <= len <= 12`, and record `k_actual`, `souls_sha256`, `souls_review` and stage `reviewed`. With `--souls DIR`: copy, validate and go straight to `reviewed` with `souls_review = "使用既有 SOUL（--souls）"`.
  - `resume RUN_DIR` takes no bill or k/R. It reads the bill from `run_dir/bill.txt` and refuses (exit 2) if the current `MODEL` differs from `meta.model`. In stage `new` it regenerates; in `generated` it shows the review pause again (unless `--yes`); in `reviewed` it refuses (exit 2) if `souls_digest` differs from `souls_sha256`, then continues the simulation; in `done` it prints the report path.
  - It then runs the simulation, analysis, summary, `votes.csv` and `report.md`, and prints the report path. Return codes: 0 on success, 2 on argument errors (k or R out of range, missing bill), 3 on `LLMError` (printed along with the hint `可用 --resume <run_dir> 接續`).
  - `client=None` builds `OpenAIClient(load_settings())`

- [ ] **Step 1: Write the failing tests** (all with a FakeClient, `tmp_path` as `--out`, and the real `data/bill_police_art8.pdf`)

```python
def test_full_run_yes(tmp_path):
    fake = FakeClient(responder)
    assert main(["run","data/bill_police_art8.pdf","-k","3","-R","1","--yes","--out",str(tmp_path)], client=fake) == 0
    run = next(tmp_path.iterdir())
    for f in ["meta.json","transcript.jsonl","votes.csv","report.md"]: assert (run/f).exists()
    assert len(list((run/"souls").glob("*.md"))) == 3
    assert len(fake.calls) == (1 + 3) * 3 + 2

def test_review_pause_uses_edited_souls(tmp_path):
    # input_fn edits one soul file's name before returning; report.md contains the edited name
    # meta souls_review == "人工確認"

@pytest.mark.parametrize("args", [["-k","13"],["-k","0"],["-R","6"],["-R","0"]])
def test_range_errors(tmp_path, args): assert main(["run","data/bill_police_art8.pdf",*args,"--yes","--out",str(tmp_path)], client=FakeClient(responder)) == 2

def test_llm_error_then_resume(tmp_path):
    # first client raises LLMError partway → return 3; main(["resume", run_dir]) → 0, report exists

def test_resume_at_generated_stage_pauses_for_review(tmp_path):
    # input_fn raises KeyboardInterrupt at the review pause → meta stage == "generated"
    # resume without --yes calls input_fn again before any vote call

def test_resume_refuses_edited_souls_and_changed_model(tmp_path):
    # stage reviewed, then edit a soul file → resume returns 2; restore it, change MODEL → resume returns 2

def test_edited_roster_updates_k_actual(tmp_path):
    # input_fn deletes one of 3 generated souls → meta k_actual == 2, votes.csv has 2 rows
```

- [ ] **Step 2:** `uv run pytest tests/test_cli.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement with argparse subcommand `run`. To tell whether `-k` or `-R` was passed explicitly, use the default `None` and fill in 6 and 2 after validation.
- [ ] **Step 4:** `uv run pytest -v`. Expected: all pass.
- [ ] **Step 5:** `git add policysim/cli.py tests/test_cli.py && ai-commit`

### Task 9: Live run, model choice, README, example output

**Files:**
- Create: `README.md`, `examples/<run>/` (a full copy of one real run)

- [ ] **Step 1:** Choose the default free model. Use `curl https://openrouter.ai/api/v1/models` and keep the ids ending in `:free` with context ≥ 64k. Try 2–3 of them with a smoke run (`-k 2 -R 1 --yes`) and pick the one with valid JSON and fluent zh-TW. If the user has no OpenRouter key in `.env`, ask them for one (they paste it into `.env` themselves) or use the local LM Studio model (`lms ps` shows the loaded model, base URL `http://localhost:1234/v1`).
- [ ] **Step 2:** Full run: `uv run policysim run data/bill_police_art8.pdf -k 6 -R 2 --yes`. Read `report.md`. Confirm the warnings section, stats table and the four AI sections are present and in zh-TW, and confirm `transcript.jsonl` has 32 `done` rows (the attempt row count may be higher because of retries).
- [ ] **Step 3:** Copy the run to `examples/police-art8-k6-R2/`.
- [ ] **Step 4:** Write `README.md` in zh-TW: purpose and SDG, a mermaid flow diagram, install (`uv sync`), the `.env` setup for OpenRouter and for a local LLM, usage and parameters (k, R, --yes, --souls, --resume), the AI/Python/人 division-of-labour table, every rule threshold from Global Constraints, the example output link and the limitations disclaimer.
- [ ] **Step 5:** `git add README.md examples && ai-commit`

### Task 10: PoC experiments and findings

**Files:**
- Create: `poc/consistency.py`, `poc/compare_rounds.py`, `poc/real_opinions.md`, `poc/findings.md`, `poc/results/…`

**Interfaces:**
- Consumes: `prompts.vote`, `parse_vote`, `load_souls`, `OpenAIClient`, `main`
- `poc/consistency.py <souls_dir> <bill> --n 5`: for each persona, casts vote 0 n times (fresh, no transcript reuse) and writes `poc/results/consistency.csv` (`id, run, score, reason`) plus per-persona score std.
- `poc/compare_rounds.py`: runs `main` with `--souls examples/police-art8-k6-R2/souls --yes` for R=1 and R=3, then prints std0, stdF and the sycophancy flag for each.

- [ ] **Step 1:** Implement both scripts and smoke-test them with the FakeClient-free path against the local LM Studio model (`-n 1`).
- [ ] **Step 2:** Run them for real on the local LLM: consistency with n=5, then the R=1 and R=3 comparison. Save outputs under `poc/results/`.
- [ ] **Step 3:** Research 3–5 real opinions on roadside saliva drug testing (news, groups, scholars: false positives, privacy, legal basis, prescribed medication) with source URLs. Write `poc/real_opinions.md` as a table: opinion, source, covered by the AI run? (cite which persona or speech), plus whether the AI's persona list included 依處方服藥者 unprompted.
- [ ] **Step 4:** Write `poc/findings.md`: consistency results, sycophancy across R, 2 good and 2 failure examples quoted from the transcripts (stereotype, knowledge distortion, unexplained vote change, and so on), each with an improvement idea.
- [ ] **Step 5:** `git add poc && ai-commit`

### Task 11: Word proposal

**Files:**
- Create: `proposal/build_docx.py`, `proposal/flow.mmd`, `proposal/flow.png`, `proposal/構想書.docx`

- [ ] **Step 1:** Write `proposal/flow.mmd` (spec §3 flow) and render it: `npx -y @mermaid-js/mermaid-cli -i proposal/flow.mmd -o proposal/flow.png -w 1600 -b white`.
- [ ] **Step 2:** `proposal/build_docx.py` (dev dep `python-docx`) builds `構想書.docx` in zh-TW. It sets the East Asian font to 微軟正黑體 via `w:eastAsia`. Contents:
  - cover: title, 姓名／學號 left blank, 路線 B（＋C 失敗分析）, SDG 16 / 3.6 / 10
  - the 7 elements in order: 問題與使用者; 現在的做法 (public hearings, the 公共政策網路參與平台, and their blind spots); 分工表 (from the spec §4 table); AI 能力邊界 (from `poc/findings.md` and `poc/real_opinions.md` with tables); 風險 (cost of errors, misuse as "民意", privacy, unfairness to under-represented groups and stereotypes); 設計 (flow.png plus a CLI usage scenario with excerpts from the example report); 下一步
  - appendix: GitHub link placeholder, how to run
- [ ] **Step 3:** `uv run --group dev python proposal/build_docx.py`. Then convert to text (`uv run --with docx2txt python -I -c …`) and check that all 7 headings and the 分工表 rows are present.
- [ ] **Step 4:** `git add proposal && ai-commit`

### Task 12: Publish to GitHub (needs user confirmation)

- [ ] **Step 1:** Ask the user to confirm a repo name (proposed: `policy-persona-sim`), public visibility and that `SDG期末專題說明.pdf` stays out of the repo (course material). Add it to `.gitignore` before the first push.
- [ ] **Step 2:** After they confirm, run `gh repo create <name> --public --source . --push`. Put the URL into the README and the proposal appendix, rebuild the docx and commit with `ai-commit`, then push.
