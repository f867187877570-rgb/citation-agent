using System;
using System.Diagnostics;
using System.IO;
using System.Net.Sockets;
using System.Threading;

// 启动 WebUI：定位 webui/server.py，找 Python，拉起服务，等端口就绪后打开浏览器。
// 若端口已在监听，则只打开浏览器（不重复启动）。
class WebUILauncher
{
    const int PORT = 8765;

    static bool PortOpen()
    {
        try
        {
            using (var c = new TcpClient())
            {
                var ar = c.BeginConnect("127.0.0.1", PORT, null, null);
                if (!ar.AsyncWaitHandle.WaitOne(400)) return false;
                c.EndConnect(ar);
                return true;
            }
        }
        catch { return false; }
    }

    static string FindPython()
    {
        string env = Environment.GetEnvironmentVariable("PYTHON");
        if (!string.IsNullOrEmpty(env) && File.Exists(env)) return env;

        string[] candidates = new string[]
        {
            "python.exe",
            @"C:\Python313\python.exe",
            @"C:\Python312\python.exe",
            @"C:\Python311\python.exe",
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                         @"Programs\Python\Python313\python.exe"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                         @"Programs\Python\Python312\python.exe"),
        };
        foreach (var c in candidates)
        {
            if (c == "python.exe")
            {
                try
                {
                    var p = Process.Start(new ProcessStartInfo("python", "--version")
                    { UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardError = true,
                      CreateNoWindow = true });
                    p.WaitForExit(4000);
                    if (p.ExitCode == 0) return "python";
                }
                catch { }
            }
            else if (File.Exists(c)) return c;
        }
        return null;
    }

    /// <summary>
    /// 打开 URL。依次尝试：
    ///   ① 指定浏览器（--browser=路径）
    ///   ② 系统默认浏览器（ShellExecute）
    ///   ③ rundll32 url.dll,FileProtocolHandler
    /// 不再调用 explorer.exe：在某些环境里直接拉起 explorer 会报 0xc0000142（DLL 初始化失败）。
    /// </summary>
    static void OpenUrl(string url, string browser)
    {
        if (!string.IsNullOrEmpty(browser))
        {
            try
            {
                Process.Start(new ProcessStartInfo(browser, "\"" + url + "\"") { UseShellExecute = false });
                return;
            }
            catch (Exception ex)
            {
                Console.WriteLine("[提示] 指定浏览器启动失败: " + ex.Message);
            }
        }

        try
        {
            Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
            return;
        }
        catch (Exception ex1)
        {
            Console.WriteLine("[提示] 默认浏览器启动失败: " + ex1.Message);
        }

        try
        {
            Process.Start(new ProcessStartInfo("rundll32.exe", "url.dll,FileProtocolHandler \"" + url + "\"")
            { UseShellExecute = false, CreateNoWindow = true });
            return;
        }
        catch (Exception ex2)
        {
            Console.WriteLine("[提示] 仍无法打开浏览器: " + ex2.Message);
        }

        Console.WriteLine("请手动在浏览器中打开: " + url);
    }

    static void Main(string[] args)
    {
        try { Console.OutputEncoding = System.Text.Encoding.UTF8; } catch { }
        Console.Title = "著名学者引用调研智能体 · WebUI";
        bool noBrowser = Array.IndexOf(args, "--no-browser") >= 0;
        string browser = null;
        foreach (var a in args)
        {
            if (a.StartsWith("--browser=")) browser = a.Substring("--browser=".Length).Trim('"');
        }
        string root = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        string webui = Path.Combine(root, "webui");
        string server = Path.Combine(webui, "server.py");

        Console.WriteLine("目录: " + root);

        if (!File.Exists(server))
        {
            Console.WriteLine("[错误] 找不到 webui\\server.py，请确认 exe 放在 02_著名学者引用智能体 目录下。");
            Console.WriteLine("按任意键退出…");
            Console.ReadKey();
            return;
        }

        if (PortOpen())
        {
            Console.WriteLine("检测到 127.0.0.1:" + PORT + " 已在运行，直接打开浏览器。");
            if (!noBrowser) OpenUrl("http://127.0.0.1:" + PORT, browser);
            else Console.WriteLine("请手动访问: http://127.0.0.1:" + PORT);
            return;
        }

        string python = FindPython();
        if (python == null)
        {
            Console.WriteLine("[错误] 未找到 Python。请安装 Python 并勾选 Add to PATH，或设置环境变量 PYTHON。");
            Console.WriteLine("按任意键退出…");
            Console.ReadKey();
            return;
        }
        Console.WriteLine("Python: " + python);

        var psi = new ProcessStartInfo(python, "\"" + server + "\"");
        psi.WorkingDirectory = webui;
        psi.UseShellExecute = false;
        psi.CreateNoWindow = false;
        // 控制台默认代码页可能不是 UTF-8；显式告诉 Python 用 UTF-8 输出，避免 print 中文崩溃
        psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        psi.EnvironmentVariables["PYTHONUTF8"] = "1";
        Process proc;
        try
        {
            proc = Process.Start(psi);
        }
        catch (Exception ex)
        {
            Console.WriteLine("[错误] 启动失败: " + ex.Message);
            Console.ReadKey();
            return;
        }

        Console.Write("等待服务就绪");
        bool ok = false;
        for (int i = 0; i < 100; i++)
        {
            if (PortOpen()) { ok = true; break; }
            if (proc.HasExited) break;
            Thread.Sleep(300);
            if (i % 5 == 0) Console.Write(".");
        }
        Console.WriteLine();
        if (ok)
        {
            Console.WriteLine("服务已启动: http://127.0.0.1:" + PORT);
            if (!noBrowser) OpenUrl("http://127.0.0.1:" + PORT, browser);
            else Console.WriteLine("请手动访问: http://127.0.0.1:" + PORT);
            Console.WriteLine("若浏览器提示「现有实例正在以提升的权限运行」，点「是」即可，或手动复制上面的地址。");
            Console.WriteLine("关闭本窗口（或按 Ctrl+C）即结束服务。");
        }
        else
        {
            Console.WriteLine("[警告] 未检测到端口 " + PORT + "，请查看上面的日志。");
        }

        // 关闭启动器时一并结束子进程，避免留下孤儿服务
        AppDomain.CurrentDomain.ProcessExit += (s, e) => { try { if (!proc.HasExited) proc.Kill(); } catch { } };
        Console.CancelKeyPress += (s, e) => { try { if (!proc.HasExited) proc.Kill(); } catch { } };

        proc.WaitForExit();
        Console.WriteLine("服务已退出。按任意键关闭…");
        Console.ReadKey();
    }
}
