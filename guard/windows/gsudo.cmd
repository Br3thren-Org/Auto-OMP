@rem The same refusal as in the file without .cmd, for cmd and PowerShell.
@echo %~n0: refused by Auto-OMP. Agents must not run commands as administrator or change the host (services, the registry, files under C:\Windows, installed programs). If the host blocks you, record it as a blocker with the exact error and carry on with other work.>&2
@exit /b 1
