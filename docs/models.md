# Models, advisors and the agent budget

By default Auto-OMP doesn't choose models: each agent uses whatever its CLI is configured with. A team's
roster can give roles or kinds of work their own model ([Choosing models per role](#choosing-models-per-role)),
and a [solo omp run](solo-omp.md) takes `AUTO_OMP_MODEL=<provider/model>`.

## omp

- Set the models in `~/.omp/agent/config.yml` (`modelRoles`, fallback chains, retry settings).
- Advisors (`~/.omp/agent/WATCHDOG.yml`) are optional. If you use them, an agent-end advisor such as a
  "steerer" works best for unattended runs: it reviews the work after each turn and raises the next
  step, without adding requests alongside a running turn.
- omp reads its config only at startup, so restart the runs after changing it.

## Claude Code

- `auto-claude.sh` runs Claude Code under its own profile directory (`CLAUDE_CONFIG_DIR`), so your
  normal `claude` setup is untouched. The default is `~/.claude-auto`; set `AUTO_CLAUDE_PROFILE` to use
  another directory. Create it and give it a `settings.json` before the first start.
- Configure that profile's `settings.json` as you like: API endpoint, models, plugins, MCP servers,
  subagent limits (`CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`).
- The runner's goal condition expects an **`architect` subagent** in the profile
  (`<profile>/agents/architect.md`). It plans before features and reviews after them, and the goal is
  only met once its latest review finds no important issues. Create one, or edit `GOAL_SUFFIX` in
  `auto-claude.sh`.

## Planner

- With omp, `auto-plan.sh` uses `AUTO_PLAN_OMP_MODEL` if it is set, else the roster's `@route planner`
  line, else omp's default model. Set
  `AUTO_PLAN_OMP_FALLBACK` to try a second model if the first fails.
- With Claude it uses `AUTO_PLAN_CLAUDE_MODEL` (default `sonnet`) in the same profile as `auto-claude.sh`.

## Choosing models per role

Without these lines every agent runs on omp's default model. With them, the roster says
what `fast`, `balanced` and `strong` mean and who gets which:

```text
@model fast     openscale/deepseek/deepseek-v4.1-flash      # any provider/model that omp knows
@model balanced anthropic/claude-sonnet-5-5
@model strong   anthropic/claude-opus-5-5:high              # an omp thinking level may follow

@route *          balanced
@route gatekeeper fast          # lands reviewed items: bounded, mostly tool calls
@route auditor    strong        # high-risk review
@route planner    strong        # auto-plan.sh, when it plans the next cycle
@route size:L     strong        # a claimed item's size, also prio:P0, area:billing, tag:stack
@route critic     openai/gpt-5.2   # an explicit model instead of a tier

@escalate-after 1               # default 1; 0 turns escalation off
@fallback strong  openscale/deepseek/deepseek-v4.1-flash    # only if the tier's model isn't available
```

`@route` takes an agent's name, a kind, `*`, `planner`, `architect` (see
[Starting from a brief](architect.md)), or an item rule. A model is chosen when a session starts, and the
first of these that applies wins:

1. **An override:** `auto-team.sh route <repo> <agent> <tier | provider/model>`, from the agent's next
   session until you set it to `auto`. Use `cancel` and `retry` to apply it right away.
2. **Escalation:** an item that was rejected `@escalate-after` times (a failed gate or review; a conflict
   with main doesn't count) is reworked on `strong`, if the roster defines it. Only that item: once it is
   submitted the agent goes back to its usual model.
3. **Item rules** for the item the agent has claimed (the last matching line).
4. The agent's **name**, then its **kind**, then **`*`**.

If `T claim` or a rejection gives an agent work that belongs on another model, it ends the session and the
next one continues that claim on the right model. That costs one extra session start, and is off
with `@fresh off`.

**Fallback isn't escalation.** Before a session starts, the runner checks (without a provider call) that
omp knows the exact model. If it doesn't, the runner uses the tier's `@fallback`; without one the agent is
marked FAILED. Auto-OMP never picks another provider by itself. omp has its own fallback for calls that
fail mid-session (`retry.modelFallback` in its config), which Auto-OMP leaves alone; the overview shows
the model that really answered.

`start` refuses a roster with mistakes in these lines. Each session's model, tier and reason are in
`~/.omp/auto-omp/<run>.events.jsonl`.

## Advisors: a second model guiding each agent

omp can pair a session with an advisor: a second model that reads the agent's turns and injects notes
when it drifts. The team uses this to let a cheap or local model guide the workers. On every
`start`, each agent gets `<its checkout>/.omp/WATCHDOG.yml`, which `.git/info/exclude` keeps out of
git. Two advisors are defined:

- `steerer` runs when the agent stops. If the goal isn't finished, or the last piece of work is
  untested, unsubmitted or off-scope, it wakes the agent with the next step.
- `guide` reviews every few turns while the agent works. It exists only when the roster names a model.

Both get instructions written for the agent's kind. For example, builders get flagged for work they
haven't claimed or for tests they say pass but never ran. Integrators get flagged for merging without
running the gates or for letting the queue pile up. Choose the models in the roster:

```text
@advisor *          local/inkling-2-mini   # every agent without a more specific line
@advisor integrator local/qwen4            # a stronger model for the integrator
@advisor auditor    off                    # no advisors for auditors
@advisor-every 3                           # the guide reviews every 3rd turn (default 3)
```

The model is any `provider/model` that omp knows (add a local endpoint in `~/.omp/agent/models.yml`).
If no `@advisor` line matches, only the `steerer` runs, on omp's `advisor` model role. Advisors never
make the agent wait for them. A team of 24 can still send a local server about one review per agent
every few turns, so raise `@advisor-every` if it can't keep up.
`auto-team.sh advisors <repo>` rewrites the files from the roster; running agents pick them up when
they restart.

## Agent budget

Many providers cap concurrent requests. Before starting, every runner checks that the live runs fit in
the agent budget: `AUTO_AGENT_BUDGET` if set, else the number in `~/.config/auto-omp/budget`, else 4.
Set it once to your provider's limit:

```bash
./auto-team.sh budget 24   # writes ~/.config/auto-omp/budget (systemd services read it too)
./auto-team.sh budget      # shows the budget and how much is in use
```

- an `auto-claude.sh` run counts as 4 (a main agent plus up to 3 subagents)
- an `auto-omp.sh` run counts as `AUTO_OMP_AGENTS` (default 4)
- a team counts as 1 per agent, so a 24-agent roster needs a budget of 24

A run counts while its tmux session is up and it isn't marked done or failed.
