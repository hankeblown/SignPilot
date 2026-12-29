// Windows updater. No elevation, network, scripts or package-supplied commands.
// Trust is derived from the installed SignPilot binary, never from a download.
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Cryptography.Pkcs;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

static class UpdateHost
{
    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
    struct FileInfoData
    {
        public uint size;
        public string path;
        public IntPtr handle, subject;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct TrustData
    {
        public uint size;
        public IntPtr callbacks, client;
        public uint ui, revocation, choice;
        public IntPtr file;
        public uint action;
        public IntPtr state, url;
        public uint flags, context;
    }

    [DllImport("wintrust.dll", ExactSpelling=true)]
    static extern int WinVerifyTrust(IntPtr owner, ref Guid action, ref TrustData data);

    static bool Trusted(string path)
    {
        var file = new FileInfoData { size=(uint)Marshal.SizeOf(typeof(FileInfoData)), path=path };
        var data = new TrustData { size=(uint)Marshal.SizeOf(typeof(TrustData)), ui=2, choice=1,
            revocation=1, flags=0x80, file=Marshal.AllocHGlobal((int)file.size) };
        Marshal.StructureToPtr(file, data.file, false);
        try {
            var policy = new Guid("00AAC56B-CD44-11d0-8CC2-00C04FC295EE");
            return WinVerifyTrust(new IntPtr(-1), ref policy, ref data) == 0;
        } finally {
            Marshal.DestroyStructure(data.file, typeof(FileInfoData));
            Marshal.FreeHGlobal(data.file);
        }
    }

    static void Require(bool ok)
    {
        if (!ok) throw new InvalidDataException();
    }

    static void CheckPath(string path)
    {
        Require(Path.IsPathRooted(path) && !path.StartsWith(@"\\") &&
            String.Equals(Path.GetFullPath(path), path, StringComparison.OrdinalIgnoreCase) &&
            (File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0);
    }

    static X509Certificate2 Signer(string path)
    {
        CheckPath(path);
        Require(String.Equals(Path.GetFileName(path), "SignPilot.exe", StringComparison.OrdinalIgnoreCase));
        Require(FileVersionInfo.GetVersionInfo(path).ProductName == "SignPilot");
        var cert = new X509Certificate2(X509Certificate.CreateFromSignedFile(path));
        Require(cert.Extensions.OfType<X509EnhancedKeyUsageExtension>().Any(
            e => e.EnhancedKeyUsages.Cast<Oid>().Any(o => o.Value == "1.3.6.1.5.5.7.3.3")));
        return cert;
    }

    static string Mode(string path, X509Certificate2 signer)
    {
        if (signer.SubjectName.RawData.SequenceEqual(signer.IssuerName.RawData)) {
            Require(signer.NotBefore <= DateTime.Now && DateTime.Now <= signer.NotAfter);
            return "local";
        }
        Require(Trusted(path));
        return "trusted";
    }

    static string Digest(byte[] bytes)
    {
        using (var hash = SHA256.Create())
            return BitConverter.ToString(hash.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant();
    }

    static string CheckFolder(string target, string work)
    {
        CheckPath(target);
        CheckPath(work);
        Require(String.Equals(Path.GetDirectoryName(work), Path.GetDirectoryName(target), StringComparison.OrdinalIgnoreCase));
        Require(Regex.IsMatch(Path.GetFileName(work), @"\A\.signpilot-update-[a-z0-9_]{8}\z"));
        return Path.Combine(work, "SignPilot.exe");
    }

    static void Verify(string target, string work, string version, string expected)
    {
        var next = CheckFolder(target, work);
        CheckPath(next);
        Require(Regex.IsMatch(version, @"\A(?:0|[1-9][0-9]{0,7})(?:\.(?:0|[1-9][0-9]{0,7})){2}\z"));
        Require(Regex.IsMatch(expected, @"\A[0-9a-f]{64}\z"));
        Require(new FileInfo(next).Length <= 67108864);
        byte[] bytes = File.ReadAllBytes(next);
        Require(Digest(bytes) == expected);
        using (var current = Signer(target))
        using (var incoming = Signer(next)) {
            string mode = Mode(target, current);
            if (mode == "local") {
                // A self-signed file has no public trust chain. Require an independent
                // signature over the entire file from the exact installed certificate.
                Require(current.RawData.SequenceEqual(incoming.RawData));
                string proof = next + ".p7s";
                CheckPath(proof);
                Require(new FileInfo(proof).Length <= 131072);
                var cms = new SignedCms(new ContentInfo(bytes), true);
                cms.Decode(File.ReadAllBytes(proof));
                Require(cms.Detached && cms.SignerInfos.Count == 1 && cms.ContentInfo.Content.SequenceEqual(bytes));
                var who = cms.SignerInfos[0];
                Require(who.DigestAlgorithm.Value == "2.16.840.1.101.3.4.2.1" &&
                    who.Certificate != null && current.RawData.SequenceEqual(who.Certificate.RawData));
                cms.CheckSignature(true);
            } else {
                // Managed public signing services can rotate leaf certificates.
                Require(current.SubjectName.RawData.SequenceEqual(incoming.SubjectName.RawData) &&
                    current.IssuerName.RawData.SequenceEqual(incoming.IssuerName.RawData) && Trusted(next));
            }
        }
        var before = FileVersionInfo.GetVersionInfo(target);
        var after = FileVersionInfo.GetVersionInfo(next);
        Require(after.ProductVersion == version && new Version(version) > new Version(before.ProductVersion));
    }

    static Process Start(string target, string home, bool probe)
    {
        var info = new ProcessStartInfo(target, probe ? "--version" : "") {
            UseShellExecute=false, CreateNoWindow=true, RedirectStandardOutput=probe,
            WorkingDirectory=Path.GetDirectoryName(target)
        };
        info.EnvironmentVariables["PYINSTALLER_RESET_ENVIRONMENT"] = "1";
        info.EnvironmentVariables["SIGNPILOT_HOME"] = home;
        return Process.Start(info);
    }

    static bool Probe(string target, string home, string version)
    {
        try {
            using (var p = Start(target, home, true)) {
                if (!p.WaitForExit(30000)) { p.Kill(); return false; }
                return p.ExitCode == 0 && p.StandardOutput.ReadToEnd().Trim() == "SignPilot " + version;
            }
        } catch { return false; }
    }

    static void Replace(string source, string destination, string backup)
    {
        // PyInstaller's parent can hold the previous file a little longer.
        for (int i=0; ; i++) {
            try { File.Replace(source, destination, backup, true); return; }
            catch (IOException) { if (i >= 79 || !File.Exists(source)) throw; }
            catch (UnauthorizedAccessException) { if (i >= 79 || !File.Exists(source)) throw; }
            Thread.Sleep(250);
        }
    }

    static void Mark(string work, string state)
    {
        try {
            using (var f = new FileStream(Path.Combine(work,"result.txt"), FileMode.CreateNew, FileAccess.Write)) {
                var data = Encoding.ASCII.GetBytes(state);
                f.Write(data, 0, data.Length);
            }
        } catch {}
    }

    static int Apply(string[] args)
    {
        string target=args[1], work=args[2], version=args[3], expected=args[4], home=args[7];
        int pid=Int32.Parse(args[5]);
        Require(pid > 0 && (args[6] == "restart" || args[6] == "exit"));
        Require(Path.IsPathRooted(home));
        string next=CheckFolder(target, work);
        Require(String.Equals(Path.GetDirectoryName(Process.GetCurrentProcess().MainModule.FileName), work,
                              StringComparison.OrdinalIgnoreCase));
        string previous=Path.Combine(work, "previous.exe");
        Require(!File.Exists(previous));
        Process parent = null;
        try { parent = Process.GetProcessById(pid); } catch (ArgumentException) {}
        if (parent != null) {
            using (parent) {
                try {
                    Require(String.Equals(parent.MainModule.FileName, target, StringComparison.OrdinalIgnoreCase));
                    Require(parent.WaitForExit(90000));
                } catch (InvalidOperationException) { Require(parent.HasExited); }
                catch (System.ComponentModel.Win32Exception) { Require(parent.HasExited); }
            }
        }
        bool swapped = false;
        string outcome = "rejected";
        try {
            Verify(target, work, version, expected);
            Replace(next, target, previous);
            swapped = true;
            Require(Digest(File.ReadAllBytes(target)) == expected && Probe(target, home, version));
            if (args[6] == "restart") Start(target, home, false).Dispose();
            outcome = "installed";
            try { File.Delete(previous); } catch {}
            return 0;
        } catch {
            if (swapped && File.Exists(previous)) {
                Replace(previous, target, null);
                outcome = "rolled-back";
            }
            if (args[6] == "restart" && File.Exists(target)) {
                using (var prior = Signer(target)) Mode(target, prior);
                Start(target, home, false).Dispose();
            }
            return 3;
        } finally { Mark(work, outcome); }
    }

    public static int Main(string[] args)
    {
        try {
            // A local metadata check for the settings screen. Do not contact
            // certificate services on startup. Mode/Verify enforce trust later.
            if (args.Length == 2 && args[0] == "identity") {
                using (var cert = Signer(args[1])) {
                    bool personal = cert.SubjectName.RawData.SequenceEqual(cert.IssuerName.RawData);
                    if (personal) Require(cert.NotBefore <= DateTime.Now && DateTime.Now <= cert.NotAfter);
                    Console.WriteLine(personal ? "personal" : "publisher");
                }
                return 0;
            }
            if (args.Length == 2 && args[0] == "mode") {
                using (var cert = Signer(args[1])) Console.WriteLine(Mode(args[1], cert));
                return 0;
            }
            if (args.Length == 5 && args[0] == "verify") {
                Verify(args[1], args[2], args[3], args[4]);
                Console.WriteLine("ok");
                return 0;
            }
            if (args.Length == 8 && args[0] == "apply") return Apply(args);
        } catch {}
        Console.WriteLine("invalid");
        return 2;
    }
}
