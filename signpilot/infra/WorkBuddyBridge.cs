// Desktop-only UI Automation client for WorkBuddy's daily card. No coordinates,
// browser sessions, account files, remote calls or externally supplied commands.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography.X509Certificates;
using System.Text.RegularExpressions;
using System.Threading;
using UIAutomationClient;

sealed class Card
{
    public string Heading = "", Daily = "", Amount = "", Unit = "", Button = "";
    public bool Login, Receipt, Station, Blocked, Unreadable;

    public string State()
    {
        if (Login) return "login";
        if (Blocked) return "blocked";
        if (Unreadable) return "unreadable";
        if (String.IsNullOrEmpty(Button)) return "hidden";
        if (Heading != "Buddy加油站") return Station ? "station" : "no_offer";
        if (Button == "今日已领取" || Button == "已领取" || Button == "今日已签到") return "already";
        if (Button == "领取中..." || Button == "领取中…") return "busy";
        if (Receipt || !Station || Button != "立即领取" || Daily != "每日可领" ||
            !Regex.IsMatch(Amount, @"\A[1-9][0-9]{0,4}\z") ||
            !Unit.StartsWith("积分，有效期为领取之日起", StringComparison.Ordinal))
            return "changed";
        return "ready:" + Amount;
    }
}

interface IPanel
{
    Card Read();
    bool WaitForContent();
    bool SelectStation();
    bool Claim(int points);
}

static class DailyReward
{
    // Only the explicit "查看加油站" action may change the visible window or tab.
    // This path cannot claim. The carousel may lose its button while animating.
    public static string ShowAndCheck(IPanel view, Action show)
    {
        show();
        var wait = Stopwatch.StartNew();
        bool selected = false, recheckedLogin = false;
        do {
            Thread.Sleep(100);
            string state = view.Read().State();
            if (!selected && !recheckedLogin && state == "login") {
                // On restore the client can expose a stale sign-in overlay for
                // one frame. Observe once more without invoking any control.
                recheckedLogin = true;
                Thread.Sleep(180);
            }
            else if (state == "station" && !selected) {
                if (!view.SelectStation()) return view.Read().State();
                selected = true;
                wait.Restart();
            }
            else if (state != "hidden" && state != "unreadable" && state != "station" &&
                     state != "no_offer" && state != "changed")
                return state;
            if (wait.ElapsedMilliseconds >= 1500) return state;
        } while (true);
    }

    public static string Run(IPanel view, bool claim)
    {
        Card before = view.Read();
        string state = before.State();
        if (!claim) {
            // A covered Electron window can initially expose an empty tree.
            // Reuse this reader if its document appears, without activating it.
            if (state == "unreadable" && view.WaitForContent()) return view.Read().State();
            return state;
        }
        if (!state.StartsWith("ready:", StringComparison.Ordinal)) return state;
        // The carousel reuses the same button for unrelated promotions.
        if (view.Read().State() != state) return "changed";
        if (!view.Claim(int.Parse(before.Amount))) return "changed";
        var wait = Stopwatch.StartNew();
        do {
            Thread.Sleep(100);
            Card after = view.Read();
            if (after.Login || after.Blocked) return "uncertain";
            if (after.Receipt) return "claimed:" + before.Amount;
            if (after.State() == "already") return "already";
        } while (wait.ElapsedMilliseconds < 4500);
        // A disappeared card or a transport timeout cannot prove delivery.
        return "uncertain";
    }
}

sealed class Panel : IPanel
{
    // UIAutomationClient.h property, control and pattern identifiers.
    const int TypeId = 30003, NameId = 30005, AutoId = 30011, OffscreenId = 30022;
    const int Button = 50000, StatusBar = 50017, Text = 50020, Document = 50030, InvokeId = 10000;
    const TreeScope Descendants = TreeScope.TreeScope_Descendants;
    readonly IUIAutomation ui;
    readonly IUIAutomationElement root;
    readonly IUIAutomationCondition query;
    readonly IUIAutomationCacheRequest cache;
    readonly Func<bool> stillVisible;
    IUIAutomationElement go, station;

    public Panel(IUIAutomation automation, IUIAutomationElement rootElement, Func<bool> canInvoke)
    {
        ui = automation;
        root = rootElement;
        stillVisible = canInvoke;
        // Request only the known sidebar and login controls in one provider round trip.
        query = ui.CreateOrConditionFromArray(new [] {
            ui.CreateAndCondition(Kind(Button), ui.CreateOrCondition(
                ui.CreatePropertyCondition(AutoId, "go"), Named("Buddy加油站"))),
            ui.CreateAndCondition(Kind(Text), ui.CreateOrConditionFromArray(new [] {
                Named("Buddy加油站"), Named("每日可领"), Named("登录已失效"), Named("请重新登录"),
                Named("你的登录状态已失效，请重新登录后继续操作。") })),
            ui.CreateAndCondition(Kind(StatusBar), ui.CreatePropertyCondition(AutoId, "tt"))
        });
        cache = ui.CreateCacheRequest();
        cache.TreeScope = TreeScope.TreeScope_Element;
        foreach (int property in new [] {TypeId, NameId, AutoId, OffscreenId}) cache.AddProperty(property);
    }

    IUIAutomationCondition Named(string name) { return ui.CreatePropertyCondition(NameId, name); }
    IUIAutomationCondition Kind(int kind) { return ui.CreatePropertyCondition(TypeId, kind); }

    static bool SameCard(IUIAutomationElement item, IUIAutomationElement anchor)
    {
        if (item == null || anchor == null || item.CurrentIsOffscreen != 0) return false;
        var r = item.CurrentBoundingRectangle;
        var a = anchor.CurrentBoundingRectangle;
        int height = a.bottom - a.top;
        if (height <= 0 || r.bottom <= r.top) return false;
        // Relative to the action button, never used for mouse input.
        return Math.Abs(a.right - r.right) < height * 16 && Math.Abs(a.top - r.top) < height * 6;
    }

    static string ReadText(IUIAutomationElement element, IUIAutomationElement anchor)
    {
        return SameCard(element, anchor) && element.CurrentControlType == Text
            ? (element.CurrentName ?? "").Trim() : "";
    }

    public bool WaitForContent()
    {
        // Ask only whether the renderer published a document and its first
        // child. Never focus the window, read page text, or invoke a control.
        var walker = ui.RawViewWalker;
        var wait = Stopwatch.StartNew();
        do {
            var child = walker.GetFirstChildElement(root);
            if (child != null && (child.CurrentControlType != Document ||
                                  walker.GetFirstChildElement(child) != null)) return true;
            Thread.Sleep(80);
        } while (wait.ElapsedMilliseconds < 400);
        return false;
    }

    public Card Read()
    {
        go = station = null;
        var card = new Card();
        IUIAutomationElement heading = null, daily = null, notice = null;
        var nodes = root.FindAllBuildCache(Descendants, query, cache);
        for (int i = 0; i < nodes.Length; i++)
        {
            var node = nodes.GetElement(i);
            if (node.CachedControlType == StatusBar) {
                if (notice != null) card.Blocked = true;
                notice = node;
                continue;
            }
            if (node.CachedIsOffscreen != 0) continue;
            if (node.CachedControlType == Text) {
                var parent = ui.RawViewWalker.GetParentElement(node);
                if (parent != null && parent.CurrentControlType == Button) continue;
            }
            if (node.CachedControlType == Button)
            {
                if (node.CachedAutomationId == "go") { if (go != null) card.Blocked = true; go = node; }
                else { if (station != null) card.Blocked = true; station = node; }
            }
            else if (node.CachedName == "Buddy加油站") { if (heading != null) card.Blocked = true; heading = node; }
            else if (node.CachedName == "每日可领") { if (daily != null) card.Blocked = true; daily = node; }
            else card.Login = true;
        }
        if (notice != null)
            card.Receipt = notice.FindFirst(Descendants, ui.CreateAndCondition(Kind(Text), Named("领取成功"))) != null;
        if (go == null) {
            // A hidden Electron renderer may expose no controls at all. Do not
            // mistake this for a collapsed sidebar or an unavailable reward.
            card.Unreadable = nodes.Length == 0 &&
                root.FindFirst(Descendants, ui.CreateOrCondition(Kind(Button), Kind(Text))) == null;
            return card;
        }
        card.Station = SameCard(station, go);
        card.Heading = ReadText(heading, go);
        card.Daily = ReadText(daily, go);
        if (card.Daily.Length > 0)
        {
            var walker = ui.ControlViewWalker;
            var number = walker.GetNextSiblingElement(daily);
            card.Amount = ReadText(number, go);
            if (number != null) card.Unit = ReadText(walker.GetNextSiblingElement(number), go);
        }
        card.Button = go.CurrentName;
        return card;
    }

    bool Invoke(IUIAutomationElement button, string expected)
    {
        if (button == null) return false;
        var pattern = button.GetCurrentPattern(InvokeId) as IUIAutomationInvokePattern;
        if (pattern == null || button.CurrentIsOffscreen != 0 || button.CurrentIsEnabled == 0 ||
            button.CurrentName != expected || !stillVisible()) return false;
        pattern.Invoke();
        return true;
    }

    public bool SelectStation()
    {
        return Read().State() == "station" && Invoke(station, "Buddy加油站");
    }

    public bool Claim(int points)
    {
        return Read().State() == "ready:" + points && go.CurrentAutomationId == "go" && Invoke(go, "立即领取");
    }
}

static class WorkBuddyBridge
{
    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
    struct TrustFile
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

    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr window, uint command);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, out int processId);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern IntPtr FindWindowEx(IntPtr parent, IntPtr after, string className, string title);
    [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr window, int command);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr window);

    // Electron removes the main window from Process.MainWindowHandle when
    // the user closes it to the tray. Match only the original unowned window.
    static Dictionary<int, IntPtr> TrayWindows()
    {
        var windows = new Dictionary<int, IntPtr>();
        IntPtr next = IntPtr.Zero;
        while ((next = FindWindowEx(IntPtr.Zero, next, "Chrome_WidgetWin_1", "WorkBuddy")) != IntPtr.Zero) {
            if (IsWindowVisible(next) || GetWindow(next, 4) != IntPtr.Zero) continue; // GW_OWNER
            int pid;
            if (GetWindowThreadProcessId(next, out pid) != 0)
                windows[pid] = windows.ContainsKey(pid) ? IntPtr.Zero : next;
        }
        return windows;
    }

    internal static string Publisher(string file)
    {
        var item = new TrustFile { size = (uint)Marshal.SizeOf(typeof(TrustFile)), path = file };
        var data = new TrustData { size = (uint)Marshal.SizeOf(typeof(TrustData)), ui = 2, choice = 1,
            flags = 0x1000, file = Marshal.AllocHGlobal((int)item.size) }; // Cache-only, no network.
        Marshal.StructureToPtr(item, data.file, false);
        try {
            var policy = new Guid("00AAC56B-CD44-11d0-8CC2-00C04FC295EE");
            if (WinVerifyTrust(new IntPtr(-1), ref policy, ref data) != 0) return "";
            using (var certificate = new X509Certificate2(X509Certificate.CreateFromSignedFile(file)))
                return certificate.GetNameInfo(X509NameType.SimpleName, false);
        } finally {
            Marshal.DestroyStructure(data.file, typeof(TrustFile));
            Marshal.FreeHGlobal(data.file);
        }
    }

    static bool Trusted(string file)
    {
        return Publisher(file) == "Tencent Technology (Shenzhen) Company Limited";
    }

    internal static string PrepareWindow(string action, bool visible, bool minimized, Func<bool> wake)
    {
        if (action != "claim" && action != "status" && action != "show_status") return "blocked";
        if (action != "show_status") return !visible || minimized ? "background" : "";
        return visible || wake() ? "" : "background";
    }

    // Showing a tray-hidden window with ShowWindow alone can leave its
    // renderer asleep. Ask the signed launcher to wake the existing process.
    // Never execute a registry command, URLs or user-supplied arguments.
    static bool WakeFromTray(string folder, IntPtr handle, int expectedPid)
    {
        try {
            string launcher = Path.Combine(folder, "WorkBuddy.exe");
            if (!File.Exists(launcher) || !Trusted(launcher)) return false;
            var info = FileVersionInfo.GetVersionInfo(launcher);
            int pid;
            if (info.ProductName != "WorkBuddy" || info.InternalName != "WorkBuddy" ||
                GetWindowThreadProcessId(handle, out pid) == 0 || pid != expectedPid) return false;
            if (IsWindowVisible(handle)) return true;
            return ClientLauncher.Start(launcher);
        } catch { return false; }
    }

    internal static IUIAutomation AutomationFor(string action)
    {
        IUIAutomation ui = new CUIAutomation8();
        if (action == "status" || action == "show_status") {
            // The default UIA transaction can outlive the whole read operation.
            // Limit a single RPC so a fresh process can reconnect in time.
            var settings = (IUIAutomation2)ui;
            settings.ConnectionTimeout = 1500;
            settings.TransactionTimeout = 2000;
        }
        return ui;
    }

    internal static string Failure(string action, Exception error)
    {
        // UIA_E_TIMEOUT maps to COR_E_TIMEOUT. Some providers instead return
        // HRESULT_FROM_WIN32(ERROR_TIMEOUT). Never replay a timed-out claim.
        if ((action == "status" || action == "show_status") &&
            (error is TimeoutException || error.HResult == unchecked((int)0x80131505) ||
             error.HResult == unchecked((int)0x800705b4))) return "timeout";
        return "uncertain";
    }

    static string Execute(string[] args)
    {
        if (args.Length == 2 && args[0] == "open_client")
            return ClientLauncher.Open(args[1], ClientLauncher.Start);
        if (args.Length != 2 || (args[0] != "claim" && args[0] != "status" && args[0] != "show_status"))
            return "blocked";
        if (!Regex.IsMatch(args[1], @"\A[A-Za-z]:\\")) return "blocked";
        string directory = Path.GetFullPath(Path.Combine(args[1], "versions"));
        int session = Process.GetCurrentProcess().SessionId;
        IntPtr handle = IntPtr.Zero;
        int ownerId = 0;
        var tray = TrayWindows();
        foreach (Process process in Process.GetProcessesByName("WorkBuddy-app"))
        using (process)
        {
            if (process.SessionId != session) continue;
            IntPtr candidate = process.MainWindowTitle == "WorkBuddy" ? process.MainWindowHandle : IntPtr.Zero;
            IntPtr hidden;
            if (tray.TryGetValue(process.Id, out hidden)) {
                if (hidden == IntPtr.Zero || (candidate != IntPtr.Zero && candidate != hidden)) return "blocked";
                candidate = hidden;
            }
            if (candidate == IntPtr.Zero) continue;
            string file = process.MainModule.FileName;
            var version = Directory.GetParent(file);
            if (handle != IntPtr.Zero || version.Parent == null ||
                !String.Equals(directory, version.Parent.FullName, StringComparison.OrdinalIgnoreCase) ||
                !Regex.IsMatch(version.Name, @"\A\d+(\.\d+){2,3}\z") || !Trusted(file)) return "blocked";
            handle = candidate;
            ownerId = process.Id;
        }
        if (handle == IntPtr.Zero) return "closed";
        bool visible = IsWindowVisible(handle), minimized = IsIconic(handle);
        string outcome = PrepareWindow(args[0], visible, minimized,
            delegate { return WakeFromTray(args[1], handle, ownerId); });
        if (outcome != "") return outcome;
        Action show = delegate {
            int pid;
            if (GetWindowThreadProcessId(handle, out pid) == 0 || pid != ownerId)
                throw new InvalidOperationException();
            if (IsIconic(handle)) ShowWindowAsync(handle, 9); // SW_RESTORE
            SetForegroundWindow(handle);
        };
        if (args[0] == "show_status" && (!visible || minimized)) {
            if (minimized && visible) show();
            var wait = Stopwatch.StartNew();
            while ((!IsWindowVisible(handle) || IsIconic(handle)) && wait.ElapsedMilliseconds < 1800)
                Thread.Sleep(50);
            if (!IsWindowVisible(handle) || IsIconic(handle)) return "background";
        }
        IUIAutomation ui = AutomationFor(args[0]);
        var window = ui.ElementFromHandle(handle);
        if (window.CurrentProcessId != ownerId) return "blocked";
        var panel = new Panel(ui, window, delegate {
            int pid;
            return GetWindowThreadProcessId(handle, out pid) != 0 && pid == ownerId &&
                   IsWindowVisible(handle) && !IsIconic(handle);
        });
        if (args[0] == "show_status") return DailyReward.ShowAndCheck(panel, show);
        return DailyReward.Run(panel, args[0] == "claim");
    }

    [MTAThread]
    static int Main(string[] args)
    {
        try { Console.WriteLine(Execute(args)); }
        catch (Exception e) { Console.WriteLine(Failure(args.Length == 0 ? "" : args[0], e)); }
        return 0;
    }
}
