// Built only by the Windows test suite. No live window handles, accounts or network.
using System;
using System.Collections.Generic;
using System.IO;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Interop;
using System.Windows.Automation;
using System.Windows.Threading;

sealed class WorkBuddyChecks : IPanel
{
    readonly Queue<Card> cards = new Queue<Card>();
    int claims, selections, contentChecks;
    bool canSelect = true;
    Card current;

    public Card Read() { if (cards.Count > 0) current = cards.Dequeue(); return current; }
    public bool WaitForContent() { contentChecks++; return cards.Count > 0; }
    public bool SelectStation() { selections++; return canSelect; }
    public bool Claim(int points) { claims++; return true; }

    static Card Offer(string button = "立即领取", string points = "100")
    {
        return new Card { Station = true, Heading = "Buddy加油站", Daily = "每日可领",
                          Amount = points, Unit = "积分，有效期为领取之日起1个月", Button = button };
    }
    static void Test(bool claim, string expected, int invokes, int selects, params Card[] states)
    {
        var view = new WorkBuddyChecks();
        foreach (Card c in states) view.cards.Enqueue(c);
        string result = DailyReward.Run(view, claim);
        if (expected != result || view.claims != invokes || view.selections != selects)
            throw new Exception(expected + " got " + result + " invocations " + view.claims);
    }
    // An isolated, owned WPF fixture exercises the real UIA tree and InvokePattern.
    static void NativeWindow()
    {
        IntPtr handle = IntPtr.Zero;
        Window window = null;
        int clicks = 0;
        Exception uiError = null;
        var ready = new ManualResetEvent(false);
        var ui = new Thread(delegate() {
            try {
            var panel = new StackPanel();
            var notice = new StatusBar { Height = 24 };
            AutomationProperties.SetAutomationId(notice, "tt");
            panel.Children.Add(notice);
            foreach (var name in new [] {"Buddy加油站", "每日可领", "100", "积分，有效期为领取之日起1个月"})
                panel.Children.Add(new TextBlock { Text = name });
            panel.Children.Add(new Button { Content = "Buddy加油站", Height = 24, Focusable = false });
            var action = new Button { Content = "立即领取", Width = 110, Height = 32, Focusable = false };
            AutomationProperties.SetAutomationId(action, "go");
            action.Click += delegate {
                Interlocked.Increment(ref clicks);
                action.Content = "去邀约";
                notice.Items.Add(new TextBlock { Text = "领取成功" });
            };
            panel.Children.Add(action);
            // Only InvokePattern should reach the fixture. A modal window can
            // take focus or receive unrelated mouse input on a busy desktop.
            window = new Window { Content = panel, Title = "SignPilot Test Fixture", Width = 340, Height = 235,
                ShowActivated = false, ShowInTaskbar = false, WindowStyle = WindowStyle.None,
                AllowsTransparency = true, Opacity = 0, IsHitTestVisible = false, Focusable = false };
            window.ContentRendered += delegate { handle = new WindowInteropHelper(window).Handle; ready.Set(); };
            window.Closed += delegate { window.Dispatcher.BeginInvokeShutdown(DispatcherPriority.Background); };
            window.Show();
            Dispatcher.Run();
            } catch (Exception ex) { uiError = ex; ready.Set(); }
        });
        ui.IsBackground = true;
        ui.SetApartmentState(ApartmentState.STA);
        ui.Start();
        // Cold WPF startup can take several seconds on a loaded CI worker.
        // This budget belongs to the fixture only, never to the client.
        if (!ready.WaitOne(15000)) throw new Exception("WPF test window did not open");
        if (uiError != null) throw uiError;
        try {
            UIAutomationClient.IUIAutomation automation = WorkBuddyBridge.AutomationFor("status");
            var root = automation.ElementFromHandle(handle);
            if (root.CurrentProcessId != System.Diagnostics.Process.GetCurrentProcess().Id)
                throw new Exception("Unexpected test window owner");
            var client = new Panel(automation, root, delegate { return true; });
            if (!client.WaitForContent() || clicks != 0)
                throw new Exception("The passive renderer probe should only observe the window");
            string check = DailyReward.Run(client, false);
            if (check != "ready:100" || clicks != 0) throw new Exception("Native query: " + check);
            var minimized = new Panel(automation, root, delegate { return false; });
            if (DailyReward.Run(minimized, true) != "changed" || clicks != 0)
                throw new Exception("The window was hidden before the final click");
            string result = DailyReward.Run(client, true);
            if (result != "claimed:100" || clicks != 1)
                throw new Exception("Native claim: " + result + " count " + clicks);
            string invitation = DailyReward.Run(client, true);
            window.Dispatcher.Invoke(DispatcherPriority.ApplicationIdle, new Action(delegate {}));
            if (invitation != "changed" || clicks != 1) throw new Exception("Invitation must not be invoked");
        } finally {
            window.Dispatcher.Invoke(new Action(window.Close));
            if (!ui.Join(3000)) throw new Exception("Test dispatcher did not stop");
        }
    }

    [MTAThread]
    static int Main(string[] args)
    {
        // A fixture launcher outlives the helper. It must never keep the
        // helper's reply pipe open after the verified client was started.
        string folder = AppDomain.CurrentDomain.BaseDirectory;
        if (AppDomain.CurrentDomain.FriendlyName == "IdleClient.exe") {
            File.WriteAllText(Path.Combine(folder, "started"), "");
            for (int i = 0; i < 300 && !File.Exists(Path.Combine(folder, "release")); i++)
                Thread.Sleep(50);
            return 0;
        }
        if (args.Length == 1 && args[0] == "--launch-fixture") {
            if (!ClientLauncher.Start(Path.Combine(folder, "IdleClient.exe"))) return 1;
            Console.WriteLine("already");
            return 0;
        }
        try { return Checks(); }
        catch (Exception ex) {
            while (ex != null) {
                Console.Error.WriteLine(ex.GetType().Name + " " + ex.Message);
                ex = ex.InnerException;
            }
            return 1;
        }
    }
    static int Checks()
    {
        var system = (UIAutomationClient.IUIAutomation2)new UIAutomationClient.CUIAutomation8();
        foreach (var op in new [] {"status", "show_status", "claim"}) {
            var client = (UIAutomationClient.IUIAutomation2)WorkBuddyBridge.AutomationFor(op);
            if (op == "claim") {
                if (client.TransactionTimeout != system.TransactionTimeout ||
                    client.ConnectionTimeout != system.ConnectionTimeout)
                    throw new Exception("Claim confirmation window was shortened");
            } else if (client.TransactionTimeout > 2000 || client.ConnectionTimeout > 1500 ||
                       client.TransactionTimeout == 0 || client.ConnectionTimeout == 0)
                throw new Exception("Read could stall longer than the reconnect budget");
        }
        var timeout = new TimeoutException();
        if (WorkBuddyBridge.Failure("show_status", timeout) != "timeout" ||
            WorkBuddyBridge.Failure("status", timeout) != "timeout" ||
            WorkBuddyBridge.Failure("claim", timeout) != "uncertain" ||
            WorkBuddyBridge.Failure("show_status", new InvalidOperationException()) != "uncertain")
            throw new Exception("Read timeouts cannot be mistaken for a receipt");
        const string path = @"D:\WorkBuddy\WorkBuddy.exe";
        string command = "\"" + path + "\" \"%1\"";
        if (ClientLauncher.Program(command) != path ||
            ClientLauncher.Program("\"C:\\Trae CN\\Trae CN.exe\" \"--open-url\" \"--\" \"%1\"") != @"C:\Trae CN\Trae CN.exe" ||
            ClientLauncher.Program(command + " --unsafe") != "" ||
            ClientLauncher.Program("\"\\\\host\\x\\WorkBuddy.exe\" \"%1\"") != "" ||
            ClientLauncher.Program("\"C:\\WorkBuddy\\..\\bad.exe\" \"%1\"") != "")
            throw new Exception("Unsafe login registry entry");
        if (!ClientLauncher.Matches("workbuddy", path, "WorkBuddy", "WorkBuddy",
                "Tencent Technology (Shenzhen) Company Limited") ||
            ClientLauncher.Matches("workbuddy", path, "WorkBuddy", "WorkBuddy", "unknown") ||
            ClientLauncher.Matches("qoder_cn", path, "WorkBuddy", "WorkBuddy", "Alibaba Cloud Computing Co., Ltd.") ||
            !ClientLauncher.Matches("qoder_cn", @"C:\Qoder CN Launcher.exe", "", "Qoder CN Launcher.exe",
                "Alibaba Cloud Computing Co., Ltd.") ||
            !ClientLauncher.Matches("trae_cn", @"D:\Trae CN.exe", "Trae CN", "electron.exe", "北京春田知韵科技有限公司"))
            throw new Exception("Unexpected official client match");
        if (ClientLauncher.Open("unlisted", delegate { throw new Exception("unknown client invoked"); }) != "blocked")
            throw new Exception("Only known client IDs can be opened");
        Test(false, "hidden", 0, 0, new Card());
        Test(true, "hidden", 0, 0, new Card());
        Test(false, "unreadable", 0, 0, new Card { Unreadable = true });
        Test(true, "unreadable", 0, 0, new Card { Unreadable = true });
        var lazy = new WorkBuddyChecks();
        lazy.cards.Enqueue(new Card { Unreadable = true });
        lazy.cards.Enqueue(Offer("今日已领取"));
        if (DailyReward.Run(lazy, false) != "already" || lazy.claims != 0 ||
                lazy.selections != 0 || lazy.contentChecks != 1)
            throw new Exception("A loading renderer must be readable without switching the window");
        Test(false, "station", 0, 0, new Card { Unreadable = true }, new Card { Station = true, Button = "去邀约" });
        Test(true, "unreadable", 0, 0, new Card { Unreadable = true }, Offer(), Offer());
        int wakes = 0;
        Func<bool> wake = delegate { wakes++; return true; };
        if (WorkBuddyBridge.PrepareWindow("status", false, false, wake) != "background" ||
                WorkBuddyBridge.PrepareWindow("status", true, true, wake) != "background" ||
                WorkBuddyBridge.PrepareWindow("claim", false, false, wake) != "background" ||
                WorkBuddyBridge.PrepareWindow("claim", true, true, wake) != "background" ||
                WorkBuddyBridge.PrepareWindow("claim", true, false, wake) != "" ||
                WorkBuddyBridge.PrepareWindow("show_status", true, false, wake) != "" ||
                WorkBuddyBridge.PrepareWindow("show_status", true, true, wake) != "" ||
                WorkBuddyBridge.PrepareWindow("invalid", false, false, wake) != "blocked" || wakes != 0)
            throw new Exception("Only explicit recovery of a tray window can invoke the launcher");
        if (WorkBuddyBridge.PrepareWindow("show_status", false, false, wake) != "" || wakes != 1 ||
                WorkBuddyBridge.PrepareWindow("show_status", false, false, delegate { return false; }) != "background")
            throw new Exception("Tray restore failed or unverified launcher did not stop");
        var hidden = new WorkBuddyChecks();
        hidden.cards.Enqueue(new Card { Unreadable = true });
        hidden.cards.Enqueue(new Card());
        hidden.cards.Enqueue(Offer());
        int switches = 0;
        string visible = DailyReward.ShowAndCheck(hidden, delegate { switches++; });
        if (visible != "ready:100" || switches != 1 || hidden.claims != 0 || hidden.selections != 0)
            throw new Exception("Foreground checks can only read");
        var noOffer = new Card { Button = "去邀约" };
        var tab = new Card { Station = true, Button = "去邀约" };
        var success = new Card { Button = "去邀约", Receipt = true };
        var login = new Card { Login = true };
        var station = new WorkBuddyChecks();
        foreach (var card in new [] {tab, new Card(), noOffer, Offer()}) station.cards.Enqueue(card);
        visible = DailyReward.ShowAndCheck(station, delegate { switches++; });
        if (visible != "ready:100" || switches != 2 || station.claims != 0 || station.selections != 1)
            throw new Exception("Explicit station check did not wait for the daily card: " + visible);
        var blocked = new WorkBuddyChecks();
        blocked.cards.Enqueue(tab);
        blocked.cards.Enqueue(login);
        blocked.cards.Enqueue(Offer());
        if (DailyReward.ShowAndCheck(blocked, delegate {}) != "login" ||
            blocked.claims != 0 || blocked.selections != 1)
            throw new Exception("Login must stop a foreground check");
        var opening = new WorkBuddyChecks();
        opening.cards.Enqueue(login);
        opening.cards.Enqueue(Offer("今日已领取"));
        if (DailyReward.ShowAndCheck(opening, delegate {}) != "already" || opening.claims != 0)
            throw new Exception("A transient login frame must be confirmed during a read");
        var expired = new WorkBuddyChecks();
        expired.cards.Enqueue(login);
        if (DailyReward.ShowAndCheck(expired, delegate {}) != "login" || expired.selections != 0)
            throw new Exception("Persistent login requires the user");
        var locked = new WorkBuddyChecks { canSelect = false };
        locked.cards.Enqueue(tab);
        locked.cards.Enqueue(Offer());
        locked.cards.Enqueue(Offer());
        locked.cards.Enqueue(success);
        if (DailyReward.Run(locked, true) != "station" || locked.claims != 0 || locked.selections != 0)
            throw new Exception("An approved claim may not switch to a different card");
        var covered = new WorkBuddyChecks();
        foreach (var card in new [] {new Card(), tab, Offer(), Offer(), success}) covered.cards.Enqueue(card);
        if (DailyReward.Run(covered, true) != "hidden" || DailyReward.Run(covered, false) != "station" ||
                covered.selections != 0 || covered.claims != 0)
            throw new Exception("Neither check nor claim may restore a covered window");
        Test(false, "ready:100", 0, 0, Offer());
        Test(false, "station", 0, 0, tab);
        Test(true, "no_offer", 0, 0, noOffer);
        Test(true, "login", 0, 0, login);
        Test(true, "already", 0, 0, Offer("今日已领取"));
        Test(true, "busy", 0, 0, Offer("领取中..."));
        Test(true, "changed", 0, 0, Offer(), noOffer);
        Test(true, "changed", 0, 0, Offer(), Offer("立即领取", "200"));
        Test(true, "changed", 0, 0, Offer("去邀约"));
        Test(true, "changed", 0, 0, Offer("立即领取", "100/人"));
        var unrelated = Offer(); unrelated.Daily = "邀好友领";
        Test(true, "changed", 0, 0, unrelated);
        var stale = Offer(); stale.Receipt = true;
        Test(true, "changed", 0, 0, stale);
        Test(true, "claimed:100", 1, 0, Offer(), Offer(), Offer("领取中..."), success);
        Test(true, "station", 0, 0, tab, Offer(), Offer(), success);
        Test(true, "station", 0, 0, tab, new Card(), noOffer, Offer(), Offer(), success);
        Test(true, "changed", 0, 0, Offer(), tab, Offer(), success);
        Test(true, "uncertain", 1, 0, Offer(), Offer(), noOffer);
        if (Environment.UserInteractive) NativeWindow();
        Console.WriteLine("daily reward checks passed");
        return 0;
    }
}
