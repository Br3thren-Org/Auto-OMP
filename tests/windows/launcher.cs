// Copied as omp.exe or schtasks.exe, it runs the .py of the same name beside it, or what the .to beside it names, with its own command line, untouched.
using System; using System.Diagnostics; using System.IO;
class Launcher {
  static int Main() {
    string me = Process.GetCurrentProcess().MainModule.FileName, line = Environment.CommandLine;
    int end = line[0] == '"' ? line.IndexOf('"', 1) + 1 : line.IndexOf(' ');
    string rest = end <= 0 || end >= line.Length ? "" : line.Substring(end);
    string to = Path.ChangeExtension(me, ".to"), program = File.Exists(to) ? File.ReadAllText(to) : Path.ChangeExtension(me, ".py");
    var p = Process.Start(new ProcessStartInfo(Environment.GetEnvironmentVariable("FAKE_PYTHON"), "\"" + program + "\"" + rest) { UseShellExecute = false });
    p.WaitForExit(); return p.ExitCode;
  }
}
