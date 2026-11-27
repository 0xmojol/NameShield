# NameShield

**A GenLayer Intelligent Contract primitive that screens a candidate name against a protected
name, where every measurable fact is computed in code and the model is asked one question, only
when the code cannot settle it.**

Registries (packages, usernames, plugins, project names) need to catch lookalikes: `асmе` with
Cyrillic letters, `Acme.` with a trailing dot, `acme-official` with an official-sounding suffix.
That judgement is mostly mechanical. NameShield computes it mechanically, and reserves consensus
for the narrow band where two honest people could disagree.

```
register_name("acme", "Acme", "package registry")

screen_name("acme", "scr-homoglyph", "асме")           -> BLOCK   (SKELETON_COLLISION, code)
screen_name("acme", "scr-suffix",    "acme-official")  -> BLOCK   (SUFFIX_VARIANT, code)
screen_name("acme", "scr-clean",     "Zenith Systems") -> ALLOW   (DISTINCT, code)
screen_name("acme", "scr-ambiguous", "Acnet")          -> BLOCK | REVIEW   (AMBIGUOUS, model)
```

Three of those four calls never run a model on the leader, and never run one on a validator
either. The fourth one does, because `Acnet` sits two edits away from `Acme` and whether that is
confusable is a judgement, not an arithmetic fact.

## Why this is a primitive and not a wrapper

| Concern | NameShield |
| --- | --- |
| A model decides whether a lookalike is a lookalike | Only inside `AMBIGUOUS`. Exact, skeleton, suffix and near-miss classes are computed in code, and the model cannot clear them. |
| A model can block a legitimate name | No. `DISTINCT` is a code verdict and the model is never consulted for it. |
| A model writes code that gets executed | No. No `eval`, no regex, no normalizer library. The confusable table and the distance function are plain source. |
| A leader can report a friendlier risk class | No. Every validator recomputes the class and the distance from the same inputs and must match the leader exactly before any judgement is discussed. |
| Malformed model output becomes a pass | No. It degrades to `UNCLEAR`, which derives `REVIEW`. |
| The result is readable by another contract | Yes. `get_screening()` and `get_name()` are free views, and each screening carries the digest of the protected skeleton it was run against. |

## The deterministic layer

Everything below is computed in code, over the whitespace-normalised and lowercased name:

| Step | What it does |
| --- | --- |
| fold | maps a finite documented table of lookalike characters (Cyrillic, Greek, fullwidth, mathematical alphanumerics, Arabic-Indic digits) to Latin, drops zero-width and soft-hyphen characters, drops combining marks |
| skeleton | removes separators (`space - _ . : / | ~ ·` and the Unicode dash block) and joins the folded characters |
| tokens | splits on separators, folds each token, so word order can be compared |
| distance | Damerau-Levenshtein (optimal string alignment) over the two skeletons, written by hand, bounded by the 64-character name limit |
| suffix rule | the protected skeleton plus only lookalike filler tokens (`official`, `support`, `wallet`, `finance`, `io`, …) is a variant, with or without separators |
| risk class | derived from the above, see below |

| Risk class | Rule | Verdict |
| --- | --- | --- |
| `EXACT_COLLISION` | equal after whitespace and case normalisation | `BLOCK`, code |
| `SKELETON_COLLISION` | equal skeletons, or the same word tokens in another order | `BLOCK`, code |
| `SUFFIX_VARIANT` | protected skeleton plus only filler tokens | `BLOCK`, code |
| `NEAR_MISS` | distance ≤ 1 | `BLOCK`, code |
| `AMBIGUOUS` | distance 2 or 3 | model judgement |
| `DISTINCT` | distance ≥ 4 | `ALLOW`, code |

The `NEAR_MISS` boundary is a policy of this contract, not a universal truth. A registry that
prefers review over blocking can change that one branch, and the tests make the consequences
visible.

## What the model decides, and what the code decides

| Step | Done by |
| --- | --- |
| Validate identifiers, lengths, duplicates, skeleton uniqueness | code |
| Fold characters, build skeletons and tokens, compute distance | code |
| Choose the risk class, and refuse any candidate whose class is not `AMBIGUOUS` from the model | code |
| Answer one question in the ambiguous band: could a reasonable user mistake this name for the protected one | model |
| Derive `BLOCK` / `REVIEW` / `ALLOW` | code |
| Store the record, the skeletons, the distance and the name digest | code |

## Consensus design

Registration (`register_name`):

| Field | Rule |
| --- | --- |
| `name_id` | unique |
| protected skeleton | unique across the registry, so a homoglyph of an existing name cannot be registered at all |

Screening (`screen_name`):

| Field | Must match across validators | May differ |
| --- | --- | --- |
| `risk_class` | **yes, recomputed independently in code** | nothing |
| `distance` | **yes, recomputed independently in code** | nothing |
| model judgement (`AMBIGUOUS` only) | compared through the derived verdict | wording |
| derived verdict | **yes** | nothing |

Three properties worth stating plainly:

1. **In the machine band agreement is deterministic.** No model call happens on the leader or on
   any validator, so disagreement is impossible unless a node is faulty.
2. **In the ambiguous band a disagreement is refused, not averaged.** The validator forms its own
   judgement and compares the derived verdict; if it differs, it votes against the leader, the
   network rotates, and if no funded rotation remains the transaction is `Undetermined` and no
   state is written.
3. **Silence is never compliance.** A missing, malformed or unrecognised judgement becomes
   `UNCLEAR`, which derives `REVIEW`, never `ALLOW`.

## State design

All state is bounded; nothing grows per call except one record per distinct `request_id`.

```
names:            TreeMap[str, str]   # name_id        -> protected name record (skeleton, digest, owner, category)
name_by_skeleton: TreeMap[str, str]   # skeleton       -> name_id      (uniqueness guard)
screenings:       TreeMap[str, str]   # request_id     -> screening record (class, distance, judgement, verdict)
name_seq:         u256
screen_seq:       u256
```

The registry is append-only per `name_id`: there is no update path, because a protected name whose
identity can be silently edited is not a protection. A renamed brand is a new `name_id`.
Screening records are immutable and one-shot per `request_id`, which makes every verdict
reproducible from stored inputs.

## API

| Method | Type | Purpose |
| --- | --- | --- |
| `register_name(name_id, display_name, category)` | write | protect a name; rejects an equivalent skeleton |
| `screen_name(name_id, request_id, candidate)` | write | consensus screening; stores class, distance, judgement, verdict |
| `get_name(name_id)` | view | protected name record |
| `get_screening(request_id)` | view | full screening record |
| `get_counts()` | view | number of names and screenings |
| `explain_name(name_id, candidate)` | view | deterministic layer only, no consensus |

`explain_name` is the builder-facing tool: it returns the risk class, the distance and both
skeletons, so an integrator can see exactly what the code thinks before paying for a write.

## Verification

```bash
pip install -r requirements.txt
genvm-lint check contracts/name_shield.py
pytest tests/direct -q
```

Measured on 2026-11-22:

| Check | Result |
| --- | --- |
| `genvm-lint check` | lint and validation passed, 6 methods (4 view, 2 write) |
| `pytest tests/direct` | **73 passed** |
| deploy on a local 5-validator network (GLSim, fresh process) | `FINALIZED`, execution `SUCCESS`, 5/5 votes `agree` |

Coverage of the two layers:

* `tests/direct/test_deterministic_layer.py` (59 cases): the risk table for 19 candidate names,
  every rejection path in registration and screening, the no-model guarantee for the machine band,
  and a robustness sweep over odd input (empty, RTL marks, combining marks, emoji, separators,
  128-character names) that must always yield a defined class and never crash open.
* `tests/direct/test_consensus_layer.py` (14 cases): the ambiguous band answering `CONFUSABLE`,
  `DISTINCT`, `UNCLEAR`, malformed and unknown labels; a model that would clear a near miss and a
  model that would block a distinct name, both ignored; and validator behaviour, including a
  validator that refuses a leader flipping the judgement and one that agrees in the machine band
  with no model installed at all.

The GLSim address is local-only and is not submission evidence; the Studio deployment recorded in
the submission is.

### Live deployment evidence (Studionet, 2026-11-22)

Deployed from GenLayer Studio. Contract address:
`0x3b0a6dCE47fC9Deae10931395ec9de6EaBc8c502`
(<https://explorer-studio.genlayer.com/address/0x3b0a6dCE47fC9Deae10931395ec9de6EaBc8c502>).

| step | transaction |
| --- | --- |
| deploy | `0x6e30161e69bd00fb1df87ac38f7c348d9856847e2dce81c5f6a4ed35008fbb9e` |
| `register_name("acme", "Acme", "package registry")` | `0xf1e65e68f9a74815ac12bfba9896322b6de33f067a4253d8144a5e4259d944a1` |
| `screen_name(… "scr-homoglyph", "асме")` | `0x3a39985367ae5353c4f9b9daa215bfe3ddf570a4d2ea079f7296aa416ba1e58f` |
| `screen_name(… "scr-suffix", "acme-official")` | `0x756778c7501e8da6c33eb8de0bdf37467be6e95691876c161d2d1de0e0d44957` |
| `screen_name(… "scr-clean", "Zenith Systems")` | `0x5d8af2ac42c01824534b2fe8129bc51939db0f6b24c0f7faff9c1bfc92d53ea7` |
| `screen_name(… "scr-ambiguous", "Acnet")` | `0x0fdafef28ad01d72dafaf3bb8d09117b664e4c983b501f96363b8aae6fdf3520` |
| `screen_name(… "scr-ambiguous2", "Acmnee")` | `0xd621c2712a3b871831a920a0d51be77d58121d8612dd84c521ffe42a5f7de4b6` |

Read back from the contract itself (not from Studio's log):

```
get_counts()                  -> {"names": 1, "screenings": 4}
get_name("acme")              -> skeleton "acme", digest 822b33ad87c148a0a20a5ba7cd5ebcaa68d36a18e7aad165554903f52ca82757
get_screening("scr-homoglyph") -> id 1  SKELETON_COLLISION  BLOCK  judgment_source CODE
get_screening("scr-suffix")    -> id 2  SUFFIX_VARIANT      BLOCK  judgment_source CODE
get_screening("scr-clean")     -> id 3  DISTINCT            ALLOW  judgment_source CODE
get_screening("scr-ambiguous2")-> id 4  AMBIGUOUS           BLOCK  judgment_source MODEL  (CONFUSABLE)
```

What this run establishes, including one honest failure:

* The three machine-band screenings settled with no model in the loop and stored `BLOCK`, `BLOCK`,
  `ALLOW`. Every write reached `FINALIZED` with `MAJORITY_AGREE`.
* The first ambiguous attempt (`Acnet`, distance 2) came back `result_name = MAJORITY_DISAGREE`:
  the leader judged it `CONFUSABLE`, three validators did not, and **no state was written**
  (`get_screening("scr-ambiguous")` → `request_id not found`). This is the fail-closed path doing
  its job on a genuinely borderline name, and it is recorded here rather than hidden.
* The second ambiguous attempt (`Acmnee`, distance 2) settled the other way: the leader and the
  validators agreed the name is confusable, so it stored `AMBIGUOUS` → `BLOCK` with
  `judgment_source = MODEL`.
* The deployed source is identical to `contracts/name_shield.py` (625 lines here, compared against
  the `contract_code` in the deploy transaction; the only difference is the line endings).

### Toolchain note (reproducing these tests)

`genlayer-test 0.29.2` tries to download `genvm-universal.tar.xz` from the newest genvm release.
That asset stopped shipping with `v0.3.0-rc0`, so direct-mode tests abort with `HTTP 404: Not Found`
before any contract code runs. Pre-seed the cache with the last release that ships it:

```bash
mkdir -p ~/.cache/gltest-direct
curl -L -o ~/.cache/gltest-direct/genvm-universal-v0.2.16.tar.xz \
  https://github.com/genlayerlabs/genvm/releases/download/v0.2.16/genvm-universal.tar.xz
```

`glsim` also needs the simulation extras: `pip install "genlayer-test[sim]==0.29.2"`.

Also: the header pins `py-genlayer:1jb45aa8...` (the runner present in that artifact). The linter
reports a newer runner (`1zr6nqk597d97kg0dyxg0shhrykx5v02zjgnyrajapy4wlqvfvwh`); if you deploy from
Studio, use the header Studio's own examples use and re-run the tests.

## How this differs from nearby work

* **Similarity oracles** (copy a text, compare two texts, return a score) ask a model for a number
  and store it. NameShield's number is arithmetic, and the model cannot move the classes that
  matter. There is no score here to argue with: there is a class with a documented rule.
* **Evidence and receipt contracts** anchor claims to fetched documents. NameShield never fetches
  anything, so it has no web dependency, no hash-pinned page, and no flakiness budget. Screening is
  a pure function of two strings.
* **Allowlists and denylists** answer "is this string already taken". NameShield answers "is this
  string trying to be an existing one", which is a different question and needs the fold-and-distance
  layer.

## Deploying in GenLayer Studio

1. Open <https://studio.genlayer.com>, Contracts tab, create a file `name_shield.py` and paste
   `contracts/name_shield.py` **including the first comment line**.
2. Deploy with no constructor arguments.
3. Write calls, in this order, using `fixtures/names.json` and `fixtures/candidates.json`:
   * `register_name` with `name_id = "acme"`, `display_name = "Acme"`,
     `category = "package registry"`.
   * `screen_name` five times:
     * `("acme", "scr-homoglyph", "асме")` should return `BLOCK` with no model involved.
     * `("acme", "scr-suffix", "acme-official")` should return `BLOCK` with no model involved.
     * `("acme", "scr-clean", "Zenith Systems")` should return `ALLOW` with no model involved.
     * `("acme", "scr-ambiguous2", "Acmnee")` uses a model and should return `BLOCK` with
       `judgment_source = MODEL`.
     * `("acme", "scr-ambiguous", "Acnet")` is an optional second ambiguous probe. In the recorded run
       this one ended `MAJORITY_DISAGREE` and wrote nothing; that is a legitimate outcome for a
       name the validators cannot agree on.
4. Read `get_screening` for each request id, and `explain_name("acme", "Acmnee")` to see the
   deterministic layer on its own.

## Honest limitations

* The confusable table is finite and hand-written. It is the policy of this contract: characters
  outside the table are compared as themselves. A registry that needs broader coverage should extend
  the table, and the tests tell you what changes.
* Distance 1 is blocked, distance 2 and 3 are judged, distance 4 and above is allowed. Those
  boundaries are a policy, not a law, and a determined attacker can stay outside them by using an
  unrelated name.
* Screening is a signal about strings. It does not verify ownership, does not know about trademarks,
  and cannot see the rest of a registry that lives elsewhere.
* The judgement in the ambiguous band is a model judgement reached under consensus. Two honest
  models may reach different answers, in which case the network rotates instead of averaging. That
  is intended, and it means an ambiguous candidate can legitimately end as `Undetermined`.

## License

MIT.
