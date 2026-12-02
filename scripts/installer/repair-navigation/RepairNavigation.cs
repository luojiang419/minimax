using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal static class RepairNavigation
{
    private const string Workbench = "MiniMax-H3-Workbench.exe";
    private const string BrowserArguments = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS";
    private static readonly JavaScriptSerializer Json = new JavaScriptSerializer();

    [STAThread]
    private static int Main(string[] args)
    {
        Console.OutputEncoding = Encoding.UTF8;
        bool interactive = args.Length == 0;
        try
        {
            string exe = interactive ? ChooseWorkbench() : Path.GetFullPath(args.Single());
            if (exe == null) return 0;
            if (!File.Exists(exe) || !Path.GetFileName(exe).Equals(Workbench, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("请选择已安装的 " + Workbench + "。");

            var running = Process.GetProcessesByName(Path.GetFileNameWithoutExtension(Workbench));
            try
            {
                if (running.Any(process => !process.MainModule.FileName.Equals(exe, StringComparison.OrdinalIgnoreCase)))
                    throw new InvalidOperationException("检测到其他位置的工作台正在运行。请从托盘退出后重试。");
                if (running.Length > 0 && (!interactive || MessageBox.Show(
                    "修复需要重新启动当前工作台。请先确认生成和保存操作已经结束。现在重启？",
                    "工作台界面修复", MessageBoxButtons.YesNo, MessageBoxIcon.Question,
                    MessageBoxDefaultButton.Button2) != DialogResult.Yes))
                    return 2;
                foreach (var process in running) Stop(process);
            }
            finally
            {
                foreach (var process in running) process.Dispose();
            }

            int port = GetPort();
            Console.WriteLine("正在检查工作台保存的编辑模式……");
            using (var process = Start(exe, port))
            {
                try
                {
                    Repair(process, port);
                }
                finally
                {
                    Stop(process);
                    WaitForDebugPortToClose(port);
                    Console.WriteLine("正在常规启动工作台……");
                    using (Start(exe, null)) { }
                }
            }
            Console.WriteLine("已验证导航可以切换。");
            return 0;
        }
        catch (Exception error)
        {
            Console.WriteLine("修复未完成。 " + error.Message);
            return 1;
        }
        finally
        {
            if (interactive)
            {
                Console.WriteLine("按 Enter 关闭修复工具。");
                Console.ReadLine();
            }
        }
    }

    private static string ChooseWorkbench()
    {
        string adjacent = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, Workbench);
        if (File.Exists(adjacent)) return adjacent;
        string binding = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
            "MiniMax H3 Workbench", "install-root.txt");
        string installed = File.Exists(binding) ? File.ReadAllText(binding).Trim() : null;
        using (var dialog = new OpenFileDialog
        {
            Title = "选择已安装的 MiniMax H3 工作台",
            Filter = "MiniMax H3 工作台|" + Workbench,
            FileName = Workbench,
            InitialDirectory = Directory.Exists(installed) ? installed :
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "MiniMax H3")
        })
            return dialog.ShowDialog() == DialogResult.OK ? dialog.FileName : null;
    }

    private static int GetPort()
    {
        var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        try { return ((IPEndPoint)listener.LocalEndpoint).Port; }
        finally { listener.Stop(); }
    }

    private static Process Start(string exe, int? port)
    {
        var info = new ProcessStartInfo(exe)
        {
            WorkingDirectory = Path.GetDirectoryName(exe),
            UseShellExecute = false
        };
        if (port.HasValue)
            info.EnvironmentVariables[BrowserArguments] =
                "--remote-debugging-address=127.0.0.1 --remote-debugging-port=" + port.Value;
        return Process.Start(info);
    }

    private static void Stop(Process process)
    {
        if (process.HasExited) return;
        process.Kill();
        if (!process.WaitForExit(10000))
            throw new InvalidOperationException("工作台进程未退出，请从任务管理器结束该工作台后重试。");
    }

    private static void WaitForDebugPortToClose(int port)
    {
        var timer = Stopwatch.StartNew();
        while (timer.ElapsedMilliseconds < 10000)
        {
            using (var client = new TcpClient())
            {
                try { client.Connect(IPAddress.Loopback, port); }
                catch (SocketException error)
                {
                    if (error.SocketErrorCode == SocketError.ConnectionRefused) return;
                    throw;
                }
            }
            Thread.Sleep(250);
        }
        throw new InvalidOperationException("临时工作台窗口未完全退出。请稍后手动打开工作台。");
    }

    private static Uri FindPage(Process process, int port)
    {
        var timer = Stopwatch.StartNew();
        while (timer.ElapsedMilliseconds < 30000 && !process.HasExited)
        {
            var request = WebRequest.CreateHttp("http://127.0.0.1:" + port + "/json/list");
            request.Proxy = null;
            request.Timeout = 1000;
            request.ReadWriteTimeout = 1000;
            try
            {
                using (var response = request.GetResponse())
                using (var reader = new StreamReader(response.GetResponseStream()))
                {
                    var targets = Json.Deserialize<Dictionary<string, string>[]>(reader.ReadToEnd());
                    foreach (var target in targets)
                    {
                        Uri url, socket;
                        string debugger;
                        if (target["type"] == "page" && Uri.TryCreate(target["url"], UriKind.Absolute, out url)
                            && (url.Scheme == "http" || url.Scheme == "https") && url.Host == "tauri.localhost"
                            && url.AbsolutePath == "/" && target.TryGetValue("webSocketDebuggerUrl", out debugger)
                            && Uri.TryCreate(debugger, UriKind.Absolute, out socket)
                            && socket.Scheme == "ws" && socket.Host == "127.0.0.1" && socket.Port == port)
                            return socket;
                    }
                }
            }
            catch (WebException) { }
            Thread.Sleep(250);
        }
        throw new InvalidOperationException("未找到工作台窗口。请确认已退出托盘中的其他工作台，并用日常登录的 Windows 账号运行。");
    }

    private static void Repair(Process process, int port)
    {
        Uri page = FindPage(process, port);
        using (var socket = new ClientWebSocket())
        using (var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(35)))
        {
            CancellationToken token = timeout.Token;
            socket.ConnectAsync(page, token).GetAwaiter().GetResult();
            int id = 0;
            while (!Equals(Evaluate(socket, ++id, token, "Boolean(document.querySelector('#minimax-plan'))"), true))
                Thread.Sleep(250);

            var mode = Evaluate(socket, ++id, token, @"(() => {
                const key = 'minimax.editor-mode.v1.video';
                const mode = localStorage.getItem(key);
                if (mode !== 'advanced') {
                    if (mode) return 'unchanged';
                    let draft;
                    try { draft = JSON.parse(localStorage.getItem('minimax.intervals.v1.video.new')); }
                    catch { return 'unchanged'; }
                    if (draft?.version !== 1 || draft.enabled !== true || !Array.isArray(draft.segments))
                        return 'unchanged';
                }
                localStorage.setItem(key, 'simple');
                return localStorage.getItem(key);
            })()");
            var persistence = Stopwatch.StartNew();
            if (Equals(mode, "simple"))
            {
                Console.WriteLine("已将视频编辑模式切换为简单编辑，分段草稿已保留。");
                Command(socket, ++id, token, "Page.reload", new { ignoreCache = true });
            }
            else
            {
                Console.WriteLine("当前未保存进阶编辑偏好，正在检查导航。");
            }

            var timer = Stopwatch.StartNew();
            while (timer.ElapsedMilliseconds < 20000)
            {
                try
                {
                    var enabled = Evaluate(socket, ++id, token, @"(() => {
                        const root = document.querySelector('#minimax-plan');
                        const works = root?.querySelector('.dock button[data-target=works]');
                        const overview = root?.querySelector('.dock button[data-target=overview]');
                        if (!works || !overview) return false;
                        overview.click();
                        if (root.querySelector('.page.active')?.dataset.page !== 'overview') return false;
                        works.click();
                        const changed = root.querySelector('.page.active')?.dataset.page === 'works';
                        overview.click();
                        return changed;
                    })()");
                    if (Equals(enabled, true))
                    {
                        // WebView2 异步写入 localStorage，等待落盘后再结束临时实例。
                        if (Equals(mode, "simple")) Thread.Sleep(Math.Max(0, 6000 - (int)persistence.ElapsedMilliseconds));
                        return;
                    }
                }
                catch (InvalidOperationException error)
                {
                    if (!error.Message.Contains("context") && !error.Message.Contains("navigat")) throw;
                }
                Thread.Sleep(300);
            }
            throw new InvalidOperationException("导航仍未响应。请保留工作台日志并联系支持人员。");
        }
    }

    private static object Evaluate(ClientWebSocket socket, int id, CancellationToken token, string expression)
    {
        var result = Command(socket, id, token, "Runtime.evaluate", new { expression, returnByValue = true });
        if (result.ContainsKey("exceptionDetails"))
            throw new InvalidOperationException("工作台页面无法读取或修改编辑模式。");
        var value = (Dictionary<string, object>)result["result"];
        return value["value"];
    }

    private static Dictionary<string, object> Command(ClientWebSocket socket, int id,
        CancellationToken token, string method, object parameters)
    {
        var request = Encoding.UTF8.GetBytes(Json.Serialize(new { id, method, @params = parameters }));
        socket.SendAsync(new ArraySegment<byte>(request), WebSocketMessageType.Text, true, token)
            .GetAwaiter().GetResult();
        var buffer = new byte[8192];
        while (true)
        {
            using (var message = new MemoryStream())
            {
                WebSocketReceiveResult part;
                do
                {
                    part = socket.ReceiveAsync(new ArraySegment<byte>(buffer), token).GetAwaiter().GetResult();
                    if (part.MessageType == WebSocketMessageType.Close)
                        throw new InvalidOperationException("工作台窗口在修复过程中关闭。");
                    message.Write(buffer, 0, part.Count);
                } while (!part.EndOfMessage);
                var reply = Json.Deserialize<Dictionary<string, object>>(Encoding.UTF8.GetString(message.ToArray()));
                object replyId, error;
                if (!reply.TryGetValue("id", out replyId) || !Equals(replyId, id)) continue;
                if (reply.TryGetValue("error", out error))
                    throw new InvalidOperationException((string)((Dictionary<string, object>)error)["message"]);
                return (Dictionary<string, object>)reply["result"];
            }
        }
    }
}
