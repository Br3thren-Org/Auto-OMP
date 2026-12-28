// Copied as omp.exe or schtasks.exe, it runs the .py of the same name beside it with its own command line, untouched.
using System; using System.Diagnostics; using System.IO;
class Launcher {
  static int Main() {
    string me = Process.GetCurrentProcess().MainModule.FileName, line = Environment.CommandLine;
    int end = line[0] == '"' ? line.IndexOf('"', 1) + 1 : line.IndexOf(' ');
    string rest = end <= 0 || end >= line.Length ? "" : line.Substring(end);
    var p = Process.Start(new ProcessStartInfo(Environment.GetEnvironmentVariable("FAKE_PYTHON"),
      "\"" + Path.ChangeExtension(me, ".py") + "\"" + rest) { UseShellExecute = false });
    p.WaitForExit(); return p.ExitCode;
  }
}
