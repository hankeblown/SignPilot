// The web UI supplies one built-in ID. No command line, paths, credentials,
// URLs or login parameters are accepted from the caller.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.Win32;

static class ClientLauncher
{
    [StructLayout(LayoutKind.Sequential)]
    struct StartupInfo
    {
        public int size;
        public IntPtr reserved, desktop, title;
        public uint x, y, width, height, columns, rows, fill, flags;
        public ushort show, reservedSize;
        public IntPtr reservedData, input, output, error;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct ProcessInfo
    {
        public IntPtr process, thread;
        public uint pid, tid;
    }

    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, ExactSpelling=true)]
    static extern bool CreateProcessW(string file, StringBuilder command, IntPtr processAttributes,
        IntPtr threadAttributes, bool inheritHandles, uint flags, IntPtr environment, string workingDirectory,
        ref StartupInfo startup, out ProcessInfo process);

    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);

    internal static string Program(string command)
    {
        var m = Regex.Match(command ?? "",
            @"\A""([A-Za-z]:\\[^""<>|?*:\r\n]+\.exe)""(?:\s+""--open-url""\s+""--"")?(?:\s+""%1"")?\z",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
        if (!m.Success) return "";
        string file = m.Groups[1].Value;
        return Path.GetFullPath(file) == file ? file : "";
    }

    internal static bool Matches(string id, string file, string product, string internalName, string publisher)
    {
        string name = Path.GetFileName(file).ToLowerInvariant();
        if (id == "workbuddy")
            return name == "workbuddy.exe" && product == "WorkBuddy" && internalName == "WorkBuddy" &&
                   publisher == "Tencent Technology (Shenzhen) Company Limited";
        if (id == "trae_cn")
            return name == "trae cn.exe" && String.Equals(product, "Trae CN", StringComparison.OrdinalIgnoreCase) &&
                (publisher == "北京春田知韵科技有限公司" || publisher == "Beijing Chuntian Zhiyun Technology Co., Ltd.");
        if (id == "qoder_cn" && publisher == "Alibaba Cloud Computing Co., Ltd.")
            return (name == "qoder cn launcher.exe" && internalName == "Qoder CN Launcher.exe") ||
                   (name == "qoder cn.exe" && product == "Qoder CN");
        return false;
    }

    static IEnumerable<string> Candidates(string id)
    {
        string protocol = id == "trae_cn" ? "trae-cn" : id == "qoder_cn" ? "qoder-cn" : "workbuddy";
        using (var key = Registry.ClassesRoot.OpenSubKey(protocol + @"\shell\open\command")) {
            if (key != null) yield return Program(key.GetValue("", "", RegistryValueOptions.DoNotExpandEnvironmentNames) as string);
        }
        string name = id == "trae_cn" ? "Trae CN" : id == "qoder_cn" ? "Qoder CN" : "WorkBuddy";
        string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        if (id == "qoder_cn" && !String.IsNullOrEmpty(local))
            yield return Path.Combine(local, name, "Qoder CN Launcher", "Qoder CN Launcher.exe");
        if (!String.IsNullOrEmpty(local)) yield return Path.Combine(local, "Programs", name, name + ".exe");
        string programs = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
        if (!String.IsNullOrEmpty(programs)) yield return Path.Combine(programs, name, name + ".exe");
    }

    internal static string Open(string id, Func<string, bool> start)
    {
        if (id != "workbuddy" && id != "trae_cn" && id != "qoder_cn") return "blocked";
        bool found = false;
        try {
            foreach (var file in Candidates(id)) {
                if (String.IsNullOrEmpty(file) || !File.Exists(file)) continue;
                found = true;
                using (File.Open(file, FileMode.Open, FileAccess.Read, FileShare.Read)) {
                    var info = FileVersionInfo.GetVersionInfo(file);
                    if (!Matches(id, file, info.ProductName, info.InternalName, WorkBuddyBridge.Publisher(file)))
                        continue;
                    return start(file) ? "opened" : "failed";
                }
            }
        } catch { return "failed"; }
        return found ? "blocked" : "missing";
    }

    internal static bool Start(string file)
    {
        // .NET Framework Process.Start can pass this helper's reply pipe to
        // the launcher. Python then waits for the launcher to exit before it
        // sees EOF, even when we have already returned a complete answer.
        // Pass the verified absolute executable explicitly, with no arguments,
        // no shell and no inherited handles. Do not wait for the GUI to exit.
        var startup = new StartupInfo { size = Marshal.SizeOf(typeof(StartupInfo)) };
        var command = new StringBuilder("\"" + file + "\"");
        ProcessInfo child;
        const uint CreateNoWindow = 0x08000000;
        if (!CreateProcessW(file, command, IntPtr.Zero, IntPtr.Zero, false, CreateNoWindow, IntPtr.Zero,
                            Path.GetDirectoryName(file), ref startup, out child)) return false;
        CloseHandle(child.thread);
        CloseHandle(child.process);
        return true;
    }
}
