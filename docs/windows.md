# omp agents on Windows: `auto-omp.ps1` and `auto-team.ps1`

Auto-OMP gives omp, a coding agent, one goal in one project and keeps it working until the goal is reached. Or it puts a
team of agents on a project. Begin with one agent: a team needs the same installation.
You can close the window: the agent carries on, also after a crash, and after a restart as soon as you log in.

**Before you start:** the agent approves all its own commands, shell commands included, and they run with your
rights. It can change or delete whatever you can. Only use projects that live in git, ideally with a remote.

- [Install](#install), once
- [Your first run](#your-first-run)
- [The commands](#the-commands), [removing a run](#removing-a-run), [moving Auto-OMP](#moving-auto-omp) and
  [settings](#settings)
- [A team of agents](#a-team-of-agents): [an example](#the-example-project), [start](#check-and-start), [watch](#watch-the-team),
  [stop](#stop-and-resume), [when it has finished, and the autopilot](#when-the-team-has-finished), [your own project](#your-own-project),
  [remove](#removing-a-team), [when it fails](#when-a-team-does-not-start-or-does-not-go-on)
- [What is different from Linux](#what-is-different-from-linux)
- [An unattended PC](#an-unattended-pc)
- [When a run does not start](#when-a-run-does-not-start)

## Install

You need Windows 10 or 11 (it has been tried on 11); an ordinary user account is enough. If Windows asks for
permission during an installation, allow it.

The programs are installed with `winget`, which comes with Windows. If it asks whether you accept its terms,
answer `Y`. If Windows does not find `winget`, install or update "App Installer" from the Microsoft Store, then
open a new window.

1. **PowerShell 7.** Press the Windows key and R together, type `powershell` and press Enter. Then enter this:

   ```powershell
   winget install Microsoft.PowerShell
   ```

   Close that window. It is Windows' own, older PowerShell, and nothing below works in it.

2. **Open PowerShell 7** the same way, with `pwsh` instead of `powershell`. All commands
   from here on go into this kind of window. This has to show a 7 at the front:

   ```powershell
   $PSVersionTable.PSVersion
   ```

3. **Git, Python, psmux and omp,** one after the other. psmux holds the agent's screen while no window is open.

   ```powershell
   winget install Git.Git
   winget install Python.Python.3.12
   winget install marlocarlo.psmux
   irm https://omp.sh/install.ps1 | iex
   ```

4. **Close the window and open a new one** as in step 2. Only new windows find what you have just installed.
   Each of these has to print a version. You can copy a block whole. If Windows warns that it has several lines,
   choose "Paste anyway", and press Enter at the end:

   ```powershell
   git --version
   python --version
   psmux --version
   omp --version
   ```

5. **Auto-OMP itself.** It has no installer. This puts it into the folder `Auto-OMP` in your home folder:

   ```powershell
   git clone https://github.com/Br3thren-Org/Auto-OMP.git $HOME\Auto-OMP
   ```

6. **Your name for git,** if you have never used it here. The agent commits with it.

   ```powershell
   git config --global user.name "Your Name"
   git config --global user.email "you@example.com"
   ```

## Your first run

1. **Go to your project.** It has to be a git repository. This makes a new, empty one:

   ```powershell
   git init $HOME\code\my-app
   cd $HOME\code\my-app
   ```

   For a project you already have, only `cd` to its folder.

2. **Set up omp.** Start it once, in your home folder and not in the project: after an early crash the run
   would otherwise carry on with this session of yours.

   ```powershell
   cd ~
   omp
   ```

   Follow its questions and sign in; `/login` brings you back to that. `/model` opens the list of models:
   choose one there and make it the default. omp keeps the sign-in and the default model for every project.
   `/model` with a name after it changes only the session you are in, and the run would not use that model.
   Send omp a short message to see that it answers, then leave it with `/exit` and go back to the project:

   ```powershell
   cd $HOME\code\my-app
   ```

3. **Write the goal.** A short one can go straight into the command. For anything longer than a sentence,
   use a file:

   ```powershell
   notepad goal.md
   ```

   If Notepad asks whether to create the file, answer Yes. Say what to build and what "done" means, because
   the run ends when the goal is complete. Save the file and close Notepad.

4. **Start the agent.** Keep the quotes around `'@goal.md'`:

   ```powershell
   ~\Auto-OMP\auto-omp.ps1 start . '@goal.md'
   ```

   The dot stands for the folder you are in. Without the quotes PowerShell takes `@goal` for something of
   its own and says `The splatting operator '@' cannot be used to reference variables in an expression`.
   Nothing has been started then.

5. **Watch it:**

   ```powershell
   ~\Auto-OMP\auto-omp.ps1 attach .
   ```

   This is the real omp session, and you can type to it. To leave, press Ctrl and b together, let go, then
   press d. The agent works on. Closing the window does no harm either. Don't leave with `/exit`: that ends
   omp, and Auto-OMP starts it again.

## The commands

```powershell
~\Auto-OMP\auto-omp.ps1 start  . 'Add a --json flag to every command, with tests. Commit each one.'
~\Auto-OMP\auto-omp.ps1 attach .       # the live omp session (leave: Ctrl-b d)
~\Auto-OMP\auto-omp.ps1 status .       # does it run, and its recent log
~\Auto-OMP\auto-omp.ps1 goal-state .   # active | paused | complete | none
~\Auto-OMP\auto-omp.ps1 stop   .       # stop, and don't start at logon
~\Auto-OMP\auto-omp.ps1 resume .       # carry on with a stopped or failed run
~\Auto-OMP\auto-omp.ps1 list           # every run on this PC
```

- In place of the dot you can give the project's folder: `~\Auto-OMP\auto-omp.ps1 status ~\code\my-app`. Put
  quotes and `$HOME` around a path with spaces: `"$HOME\code\my app"`.
- When omp ends with its goal complete, the run is marked done and does not start again until you `start` or
  `resume` it.
- After a crash omp is started again and carries on in the same session. When it sits idle with its goal
  unfinished, it is told to go on. The details are those of [the Linux runner](solo-omp.md).
- State and logs are in `~\.omp\auto-omp`.
- A run belongs to one project folder and is named after it: `my-app` becomes `omp-my-app`. Only the letters A
  to Z, digits, `-` and `_` count, and upper and lower case are the same. Two projects whose names come out
  the same can't both have a run: rename one of the folders before you `start` there, or remove the other run.

### Removing a run

`stop` keeps a run, so that you can `resume` it. To remove it for good, take its name from the first column of
`list`, here `omp-my-app`, and enter these three. Your project and omp's sessions stay as they are.

```powershell
~\Auto-OMP\auto-omp.ps1 stop ~\code\my-app
schtasks /delete /tn \Auto-OMP\omp-my-app /f
Remove-Item ~\.omp\auto-omp\omp-my-app.*
```

This also works when the project's folder is gone: give `stop` the path it had, which `list` shows.

### Moving Auto-OMP

Windows starts each run with the `auto-omp.ps1` that you started it with. After moving or renaming the
`Auto-OMP` folder, run `resume` from its new place for each run that should go on. The agent is restarted and
carries on:

```powershell
~\tools\Auto-OMP\auto-omp.ps1 resume ~\code\my-app
```

Until then `status` says so, and `list` shows the run with `boot:broken`. An update of PowerShell needs nothing.

## Settings

Set them before `start`, in the same window. They are kept with the run, so `resume` and a restart use them too.

```powershell
$env:AUTO_OMP_MODEL = 'provider/model'
~\Auto-OMP\auto-omp.ps1 start . '@goal.md'
```

They stay set until you close the window. A [team](#what-a-team-needs) takes no notice of `AUTO_OMP_MODEL`.

**An API key is different:** one that you set with `$env:` in the window does not reach the run,
because Windows starts the run with the variables of your account. Sign in with omp's `/login`, or set the key for your
account and `resume` or `start` the run:

```powershell
[Environment]::SetEnvironmentVariable('ANTHROPIC_API_KEY', 'your key', 'User')
```

[All settings](settings.md#in-the-environment) has the list, and
[what Windows doesn't have](settings.md#on-windows).

All runs together may use 4 agents, and one run counts as 4. For a second run at the same time, allow more:

```powershell
mkdir ~\.config\auto-omp -Force
Set-Content ~\.config\auto-omp\budget 8
```

## A team of agents

A team works through a list of tasks, the backlog. Each agent has its own copy of your project. One builds a
task, another one checks it, and only then does it reach the branch `main`.

**Every agent runs commands without asking you,** with your rights, as the single agent does. Four agents use your
model four times as fast, and that costs money or uses up your plan. Only use projects that live in git.

This chapter makes a small example project and puts a team of four on it. Enter the commands in this order, all
in PowerShell 7. For your own project, read [Your own project](#your-own-project) after that.

### What a team needs

Do all of [Install](#install), and step 2 of [Your first run](#your-first-run): omp has to be signed in and have a
default model. The whole team uses that model, unless its roster [names others](settings.md#in-the-roster).

A single agent counts as 4 agents, and four are all that may run at a time. If yours from "Your first run" is still
going, stop it first:

```powershell
~\Auto-OMP\auto-omp.ps1 stop ~\code\my-app
```

Python has to be 3.10 or later:

```powershell
python --version
```

Only the live view needs one more package. Everything else works without it:

```powershell
python -m pip install windows-curses
```

### The example project

1. **Make the project:**

   ```powershell
   git init -b main $HOME\code\notes-app
   cd $HOME\code\notes-app
   mkdir docs\goals\cycle-1
   ```

2. **Give it some code and a test:**

   ```powershell
   Set-Content .gitignore '__pycache__/'
   Set-Content notes.py @'
   def add(notes, text):
       """Return the notes with one more at the end."""
       return [*notes, text]
   '@
   Set-Content test_notes.py @'
   import unittest

   import notes


   class Notes(unittest.TestCase):
       def test_a_new_note_comes_last(self):
           self.assertEqual(notes.add(["milk"], "bread"), ["milk", "bread"])


   if __name__ == "__main__":
       unittest.main()
   '@
   ```

3. **Run the test.** It has to end with `OK`. This is the command that will check each task, so it has to work on
   Windows. Windows has no `make`, which teams on Linux use.

   ```powershell
   python -m unittest
   ```

4. **Write the goal and the backlog.** Each task is one line of this form: number, area, size (`S`, `M` or `L`),
   priority (`P0` comes first), title, a long dash, and how to see that it is done.

   ```powershell
   Set-Content docs\goals\cycle-1\GOAL.md @'
   Build a small program that keeps notes. Python only, no packages.
   It is done when every item of the backlog is on main and the tests pass.
   '@
   Set-Content docs\goals\cycle-1\BACKLOG.md @'
   # Backlog

   - [ ] c1-001 (core, S, P0): Count the notes — count(notes) returns how many there are, with a test
   - [ ] c1-002 (core, S, P1): Find notes — find(notes, word) returns the notes with that word in capitals or not, with tests
   - [ ] c1-003 (cli, S, P0): Add from the command line — python cli.py add milk writes the note into notes.txt, with a test
   - [ ] c1-004 (cli, S, P1): List from the command line — needs: c1-003. python cli.py list prints each note on a line, with a test
   '@
   ```

5. **Write the roster:** who is in the team.

   ```powershell
   Set-Content team.roster @'
   lead      | integrator | *      | Keeps the backlog and the main branch in order
   builder_a | builder    | core,* | Builds the functions
   builder_b | builder    | cli,*  | Builds the command line
   keeper    | gatekeeper | *      | Reviews finished work and lands it
   @fast-gate python -m unittest
   @needs python
   '@
   ```

   A line is name, kind, areas in the order the agent takes them (`*` is any), and a sentence for the agent. Every
   team has one `integrator`. The `gatekeeper` checks what the builders hand in and puts it on `main`.
   `@fast-gate` is the command from step 3. [All kinds](teams.md#the-roster) and
   [all settings](settings.md#in-the-roster).

6. **Commit it.** A team only sees what is on `main`. Git may warn that `LF will be replaced by CRLF`. That is harmless.

   ```powershell
   git add .
   git commit -m "A small project for a team"
   ```

### Check and start

1. **Let the doctor look first.** It costs nothing. `--gate` also runs your test command once:

   ```powershell
   ~\Auto-OMP\auto-team.ps1 doctor . '@team.roster' --gate
   ```

   Each line begins with `ok`, `warn` or `FAIL`, and says what to do. Here one `warn` is right: the project has no
   `origin`, so nothing is pushed. With a `FAIL` the team would not start.

2. **Start the team.** The first line keeps it from planning more work by itself when the backlog is done. More on that
   in [When the team has finished](#when-the-team-has-finished).

   ```powershell
   $env:AUTO_TEAM_AUTOPLAN = '0'
   ~\Auto-OMP\auto-team.ps1 start . '@docs\goals\cycle-1\GOAL.md' '@team.roster'
   ```

   Keep the quotes around the files. It takes up to a minute, and then says `Team of 4 running`. You can close the window.

The team makes a folder beside the project for each agent but the integrator: `notes-app-builder_a` and so on. Leave
them alone, and leave the files in `notes-app` alone too while the team runs: the integrator works there.

### Watch the team

```powershell
~\Auto-OMP\auto-team.ps1 status .                       # every agent, what is claimed, what waits, and any problem
~\Auto-OMP\auto-team.ps1 list                           # every team on this PC
~\Auto-OMP\auto-team.ps1 logs . builder_a               # what one agent has done lately
~\Auto-OMP\auto-team.ps1 logs . builder_a --follow      # the same, and it goes on (leave: Ctrl-c)
~\Auto-OMP\auto-team.ps1 report . 24                    # the last 24 hours: time per step, calls and tokens
~\Auto-OMP\auto-team.ps1 rate . --watch                 # tokens per second (leave: Ctrl-c)
~\Auto-OMP\auto-team.ps1 attach . builder_a             # the agent's own omp session (leave: Ctrl-b, then d)
git log --oneline main                                  # what has landed
```

A line that begins with `problem:` in `status` says what is wrong and what to enter. Leaving any of these does not stop an agent.

**The live view** shows the whole team in one window:

```powershell
~\Auto-OMP\auto-team.ps1 view .
```

| Key | Does |
| --- | --- |
| ↑ ↓ | choose an agent |
| Enter | open that agent's session |
| l | follow its log (Ctrl-c closes it) |
| c, r | stop it, start it again; asks first |
| g | all agents' screens at once. Click one to enlarge it and type to it; the button "All agents" brings them all back |
| ? | all keys |
| q | leave; the team goes on |
| Ctrl-a, then o | back to the overview from any window |

[Watching the team](view.md) has the rest. The system panel described there is not on Windows.

The view was tried on Windows 11 only, with psmux 3.4.0. With another version it says so in one line and starts all the same. If something is wrong with it then, install
that one with `winget install marlocarlo.psmux --version 3.4.0`.

### How work gets to main

1. A builder claims a task, builds it on a branch of its own and hands it in.
2. Another agent, mostly the gatekeeper, reviews it. Poor work goes back to the builder with the reason.
3. The gatekeeper merges what was reviewed and runs your `@fast-gate`. If that passes, the work is on `main`, the task is
   marked done, and `main` is pushed if there is an `origin`.
4. When no task is left, the agents finish. `status` then shows `running  complete` beside each agent: its omp is still
   open, and its work is done. Now [you can look at the work](#when-the-team-has-finished).

[How work lands](landing.md) has the details.

### Tell the team something

Enter these in the project's folder:

```powershell
~\Auto-OMP\auto-team.ps1 tell builder_a "Keep the functions in notes.py."
~\Auto-OMP\auto-team.ps1 add . "core, S, P1: Sort the notes — in_order(notes) returns them by the alphabet, with a test"
~\Auto-OMP\auto-team.ps1 wontfix . c1-002 "not needed"
```

`tell` leaves a message that the agent reads before its next task. To the agent it comes from `tester`, which is the integrator. `add` puts a new task at the end of the backlog and
prints its number. `wontfix` closes a task that nobody has started. The last two change `main` for you. They refuse
while a folder has `main` checked out: wait a minute after a start, until the integrator has gone to its own branch.
To change code yourself while the team runs, see [`land-commit`](steering.md).

One agent can be stopped and started again. Its work is kept:

```powershell
~\Auto-OMP\auto-team.ps1 cancel . builder_b
~\Auto-OMP\auto-team.ps1 retry . builder_b
```

### Stop and resume

```powershell
~\Auto-OMP\auto-team.ps1 stop .
~\Auto-OMP\auto-team.ps1 resume .
```

`stop` ends all agents and the autopilot, and they stay stopped after you log in again. Nothing is lost. `resume` lets them carry on.
`stop` also names a `resume` for each agent. You need only the one above.
If you log out or restart the PC without `stop`, the team carries on when you log in.

### When the team has finished

**See the work.** The folder still shows the integrator's branch. Stop the team and go to `main`:

```powershell
~\Auto-OMP\auto-team.ps1 stop .
git switch main
```

**Give it more work.** It starts again only with an open task. So `add` one first, which needs the integrator's branch
in the folder:

```powershell
git switch team/batch
~\Auto-OMP\auto-team.ps1 add . "cli, S, P1: Help on the command line — python cli.py help prints what it can do, with a test"
```

`add` warns that the task will most likely not be built. That is so until the team starts anew. This starts it:

```powershell
~\Auto-OMP\auto-team.ps1 start . '@docs\goals\cycle-1\GOAL.md' '@team.roster'
```

It does the new task and finishes again, as the example turned the autopilot off.

**The autopilot.** With it on, an agent plans the next round of work, 30 to 60 tasks, and the team goes on with it,
again and again. Enter these before that `start` to turn it on, for one more round at most:

```powershell
$env:AUTO_TEAM_AUTOPLAN = '1'
$env:AUTO_TEAM_MAX_CYCLES = '1'
```

The choice is kept with the team. `start` on a running team stops its agents and starts them anew. Their work is kept.
Without `AUTO_TEAM_MAX_CYCLES` there is no end. Write what you want next into `docs/goals/ROADMAP.md` on `main`, or the planner chooses.
[Autopilot](autopilot.md) has the rest.

### Your own project

- The project needs a commit on the branch `main`, and a backlog in `docs/goals/cycle-1/BACKLOG.md`. If `git branch` shows
  `master`, rename it: `git branch -M main`.
- **No backlog yet?** Write what you want into a file `brief.md`, commit it with the roster, and let one agent prepare the
  rest. The team starts when its work passes the checks. See [Starting from a brief](architect.md).

  ```powershell
  ~\Auto-OMP\auto-team.ps1 architect . '@brief.md' '@team.roster'
  ```

- `@fast-gate` has to be a command that runs on Windows and ends with an error if something is wrong, for example `npm test`
  or `python -m pytest`. Git's bash runs it, so write `/` in paths and not `\`.
- The agents' folders are fresh copies. What git does not keep, such as `node_modules`, is not in them. Only a `.env` is copied.
- If you have an `origin`, sign in once by hand, so that the team can push: `git push --dry-run origin main`.
- More agents than four need a larger budget: `~\Auto-OMP\auto-team.ps1 budget 8`. Nobody has tried more than four on Windows.

### Removing a team

This removes the team of the example with its history. Your project stays, and so does everything on `main`. Work that
has not landed stays on its branch, but what an agent has not committed is lost.

```powershell
cd $HOME\code\notes-app
~\Auto-OMP\auto-team.ps1 stop .
foreach ($agent in 'builder_a', 'builder_b', 'keeper') {
  git worktree remove --force ..\notes-app-$agent
  schtasks /delete /tn \Auto-OMP\omp-notes-app-$agent /f
  Remove-Item ~\.omp\auto-omp\omp-notes-app-$agent.*
}
schtasks /delete /tn \Auto-OMP\omp-notes-app /f
Remove-Item ~\.omp\auto-omp\omp-notes-app.*
Remove-Item -Recurse -Force ~\.omp\auto-team\notes-app, ~\.omp\auto-team\notes-app.team, .git\auto-team
Select-String -List 'auto-team batch guard' .git\hooks\* | Remove-Item
git switch main
```

The names between the quotes are the agents of the roster without the integrator. The last but one line takes away two git hooks
that call Auto-OMP. Without Auto-OMP they would refuse every commit. If `git switch main` refuses, the integrator has left
changes: commit them or throw them away, then enter it again. The folder `.omp` and the branches `team/...` and `review/...` stay. `git branch`
lists them, and `git branch -D` with a name removes one.

### When a team does not start or does not go on

`status` first: its `problem:` line has the reason. Then `logs . <agent>`. Most of
[the single agent's table](#when-a-run-does-not-start) counts here too.

| It says | What to do |
| --- | --- |
| `The splatting operator '@' cannot be used` | Put the file in quotes: `'@team.roster'`. |
| `FAIL  backlog` | There is no open task in the newest `docs/goals/cycle-N/BACKLOG.md` on `main`. Did you commit it? If the team has finished, [`add` one](#when-the-team-has-finished). |
| `FAIL  gate: cannot start` | The roster's `@fast-gate` is missing or names a program that Windows does not have. Write your test command there. |
| `FAIL  gate: '...' failed on main` | Your test command ends with an error. Run it yourself in the project and put it right. |
| `a team from a number of coders has the gate 'make test'` | On Windows give a roster file, not a number. The message has one to copy. |
| `FAIL  page check` | Take the `@render` lines out of the roster. Windows has no page check. |
| `not enough agent budget` | Another run is going. Stop it, or allow more: `~\Auto-OMP\auto-team.ps1 budget 8`. |
| `another start of this team is under way` | Wait until it has finished, or `stop` the team. |
| `'... start ...' starts the team` after `resume` | The last start did not get through. Enter the command it shows. |
| `BLOCKED` beside an agent, or `retrying` with a refused key | The model's provider refuses: a wrong key, a bill. `BLOCKED` comes only after about ten minutes. Put it right, then `retry` each agent that is `BLOCKED`. |
| `FAILED` beside an agent | omp did not start. `logs` says why. Put it right, then `retry` that agent. |
| `autopilot: activating` for more than two minutes | Auto-OMP or Python has been moved. `stop` the team from the new place and `start` it again. |
| `is no longer there, and this team was started with it` | The same. Enter the `start` command it shows. |
| Letters like `├╝` where `ü` should be | You sent the output of `python ...\autoteam` on to another command. Use `auto-team.ps1` for that. |

## What is different from Linux

- **It starts when you log in, not when the PC starts.** `boot:enabled` in `list` means at logon. A run ends
  when you log out. Locking the screen or disconnecting Remote Desktop does not end it.
- **Why not at boot:** Windows can do that, but on an administrator's account, which is what most people
  have on their own PC, the agent would get administrator rights. It also couldn't read your saved Git
  passwords, so `git push` over HTTPS would fail.
- **No Claude Code runs.** `auto-claude.sh` needs Linux.
- **Teams:** there is no `make`, so a roster needs a `@fast-gate` line, and a number in place of a roster is refused. There is no page check
  (`@render`) and no system panel in the view. Tests and builds of the agents run at low priority, but without Linux' common limit of
  70% of the machine. What a test leaves running ends with it. A project's folder can't be moved while its team runs.
  [All differences](development.md#the-windows-version).
- **The agent is kept from acting as administrator, but not locked in.** `sudo`, `gsudo` and `runas` refuse
  and tell it to note the problem and carry on. This is a guard and not a sandbox: `runas.exe` and `sudo.exe`,
  typed like that or with their full path, and `Start-Process -Verb RunAs` get round it.
  `AUTO_OMP_ALLOW_SUDO=1` turns it off.
- **A goal can have about 30,000 characters.** Put more into a file in the project and name that file in the
  goal.

## An unattended PC

- **Keep it from sleeping.** A sleeping PC runs no agent. This turns sleep off while it is plugged in; the
  screen may still go dark:

  ```powershell
  powercfg /change standby-timeout-ac 0
  ```

  A laptop also sleeps when you close its lid, unless you change that in Windows' settings.
- **Have it log in by itself.** After a restart, for example for a Windows update, the run waits until you
  log in. If nobody is there to do it, set up automatic login with Microsoft's
  [Autologon](https://learn.microsoft.com/en-us/sysinternals/downloads/autologon). The price: whoever
  switches the PC on is logged in as you.

## When a run does not start

Read what the command says first. If it says `Started` and the agent is not at work a minute later, `status`
has the reason.

| It says | What to do |
| --- | --- |
| `running scripts is disabled on this system` | You are most likely in Windows' own PowerShell. Open PowerShell 7 with `pwsh`. If PowerShell 7 says it, see [below](#scripts-are-not-allowed). |
| `cannot be run because it contained a "#requires" statement` | The same: open PowerShell 7. |
| `is not digitally signed` | You downloaded Auto-OMP as a ZIP, and Windows marks its files as foreign. See [below](#scripts-are-not-allowed). |
| `The splatting operator '@' cannot be used` | Put the goal file in quotes: `'@goal.md'`. |
| `the goal has to be one argument` | Put the goal in quotes. |
| `cannot read goal file` | The file is looked for in the folder you are in. `cd` to it, or give its full path. |
| `not found on PATH. Install what is missing, then open a new window` | Run the commands it lists, then open a new window. |
| `is a script, and a goal would not arrive whole through it` | omp was installed another way, and that omp is found first. Remove it with the tool that installed it, for example `npm uninstall -g @oh-my-pi/pi-coding-agent`. Then install omp with the command from [step 3](#install) and open a new window. |
| `already running` | This project has a run. `attach` to it, or `stop` it first. |
| `belongs to another project` | Another folder's run has the same name. Rename this project's folder, or use the path it shows, if that is the same folder. Or [remove the other run](#removing-a-run). |
| `Auto-OMP is no longer at` | You moved Auto-OMP. Enter the `resume` command it shows. |
| `agent budget: 4 of 4 agents already in use` | Another run is going. Stop it, or [allow more agents](#settings). |
| `the run is set up but did not start` | Windows starts it only while you are logged in at the PC. Remote Desktop counts, SSH does not. It starts at your next logon. If you are logged in there, most likely `pwsh.exe` is not on your account's `PATH`, as with a portable PowerShell: add its folder to that `PATH`, then `resume` the run. Or, if the run's task starts `conhost.exe`, your Windows' conhost does not take `--headless`, which is undocumented. |
| `FAILED: config: model ... isn't available` | `AUTO_OMP_MODEL` names a model omp doesn't have. `omp models` lists them. Set the right one and `start` again: `resume` keeps the old one. |
| `FAILED: restarts: omp exited 10 times in a row` | omp doesn't work. Run it by hand, as below, and see what it says. |
| `BLOCKED: ...` | The model's provider refuses: a wrong key, a bill, an unknown model. Run omp by hand, as below, and put it right. |

Run omp by hand in another folder, not in the project: the run carries on with the project's newest session, and
that would then be yours.

```powershell
cd ~
omp
```

When the cause is gone, go back to the project and let the run carry on:

```powershell
cd ~\code\my-app
~\Auto-OMP\auto-omp.ps1 resume .
```

If the run is there and nothing happens, `attach` and look: omp may be asking you something.

### Scripts are not allowed

PowerShell 7 comes with a rule that lets scripts run that you wrote or cloned with git, and refuses
downloaded ones. So after the `git clone` above there is nothing to do.

If you downloaded a ZIP instead, it unpacks to a folder called `Auto-OMP-main`. Move the one that has
`auto-omp.ps1` in it to your home folder and rename it to `Auto-OMP`, because the commands on this page look for
it there. Then take the mark off its files:

```powershell
cd ~\Auto-OMP
Get-ChildItem -Recurse | Unblock-File
```

If PowerShell 7 says that running scripts is disabled, somebody has made the rule stricter. This sets the
usual one again, for you only:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

If that changes nothing, your organisation sets the rule, and only its administrator can change it.
