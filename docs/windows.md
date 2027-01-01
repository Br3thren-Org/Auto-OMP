# One omp agent on Windows: `auto-omp.ps1`

Auto-OMP gives omp, a coding agent, one goal in one project and keeps it working until the goal is reached.
You can close the window: the agent carries on, also after a crash, and after a restart as soon as you log in.

**Before you start:** the agent approves all its own commands, shell commands included, and they run with your
rights. It can change or delete whatever you can. Only use projects that live in git, ideally with a remote.

- [Install](#install), once
- [Your first run](#your-first-run)
- [The commands](#the-commands), [removing a run](#removing-a-run), [moving Auto-OMP](#moving-auto-omp) and
  [settings](#settings)
- [What is different from Linux](#what-is-different-from-linux)
- [An unattended PC](#an-unattended-pc)
- [When a run does not start](#when-a-run-does-not-start)

## Install

You need Windows 10 or 11 (it has been tried on 11); an ordinary user account is enough. If Windows asks for
permission during an installation, allow it.

The programs are installed with `winget`, which comes with Windows. If it asks whether you accept its terms,
answer `Y`. If Windows does not find `winget`, install or update "App Installer" from the Microsoft Store, then
open a new window.

1. **PowerShell 7.** Open the Start menu, type `powershell`, press Enter and enter this:

   ```powershell
   winget install Microsoft.PowerShell
   ```

   Close that window. It is Windows' own, older PowerShell, and nothing below works in it.

2. **Open PowerShell 7:** press the Windows key and R together, type `pwsh` and press Enter. All commands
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
   Each of these has to print a version:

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

They stay set until you close the window. **An API key is different:** one that you set with `$env:` in the
window does not reach the run, because Windows starts the run with the variables of your account. Sign in with
omp's `/login`, or set the key for your account and `resume` or `start` the run:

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

## What is different from Linux

- **It starts when you log in, not when the PC starts.** `boot:enabled` in `list` means at logon. A run ends
  when you log out. Locking the screen or disconnecting Remote Desktop does not end it.
- **Why not at boot:** Windows can do that, but on an administrator's account, which is what most people
  have on their own PC, the agent would get administrator rights. It also couldn't read your saved Git
  passwords, so `git push` over HTTPS would fail.
- **No teams yet.** `auto-team.sh` and `auto-claude.sh` need Linux.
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
