using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Text;
using Godot;
using Thread = System.Threading.Thread;

namespace AIBridgeNS
{
    /// 注入游戏进程内的桥接层。
    ///
    /// 实测踩过的坑：
    ///  1. GDScript 读不到 C# 的字段/方法 → 只能用 C#。
    ///  2. 编译必须引用游戏自带的 .NET 4.x 程序集（mscorlib 4.0.0.0），
    ///     用 .NET 10 的引用会让 Mono 6.12 加载失败。
    ///  3. 自建 Node 不会被 Godot 回调 _Process → 用后台线程收包，
    ///     再把操作场景树的活投递回主线程（由游戏自己的 _Process/_Ready 驱动）。
    ///  4. Boot 里的任何异常都不能外抛，否则整个游戏启动失败。
    public static class Bridge
    {
        public static readonly int Port = ReadPort();
        static readonly string LogPath = GetLogPath();

        static int ReadPort()
        {
            var value = System.Environment.GetEnvironmentVariable("AIBRIDGE_PORT");
            int port;
            return int.TryParse(value, out port) && port > 0 && port <= 65535 ? port : 18765;
        }

        static string GetLogPath()
        {
            try { return System.IO.Path.Combine(System.IO.Path.GetDirectoryName(typeof(Bridge).Assembly.Location), "bridge.log"); }
            catch { return "bridge.log"; }
        }

        static TcpListener _listener;
        static bool _started;

        static readonly Queue<string> _reqs = new Queue<string>();
        static readonly Dictionary<int, string> _resps = new Dictionary<int, string>();
        static readonly object _lock = new object();
        static int _seq;
        static int _mainThreadId;
        static readonly HashSet<int> _waiting = new HashSet<int>();

        // A round is identified by its grid, puzzle and state array. Native Restart replaces
        // the state array, so a replay of the same puzzle is still a new round.
        static readonly string _sessionId = Guid.NewGuid().ToString("N");
        static long _roundSeq;
        static object _roundGrid;
        static object _roundState;
        static string _roundPuzzle;
        static string _roundId;
        static bool _roundSettled;

        public static void Log(string s)
        {
            try { System.IO.File.AppendAllText(LogPath, DateTime.Now.ToString("HH:mm:ss.fff") + " " + s + "\n"); } catch { }
        }

        static object _pumpReg;

        /// 把 Pump 注册到游戏的静态字段，让 Menu._Process / Player._Process 每帧调用
        static void RegisterPump()
        {
            try
            {
                if (_pumpReg != null) return;
                var t = FindType("Startup");
                if (t == null) { Log("no Startup type for pump"); return; }
                var f = t.GetField("AIBridgePump", BindingFlags.Public | BindingFlags.Static);
                if (f == null) { Log("no AIBridgePump field"); return; }
                var d = new Action(Pump);
                f.SetValue(null, d);
                _pumpReg = d;
                Log("pump registered");
            }
            catch (Exception e) { Log("register pump EX " + e.Message); }
        }

        public static void Boot()
        {
            try
            {
                _mainThreadId = Thread.CurrentThread.ManagedThreadId;
                CacheRoot();
                RegisterPump();
                if (_started) return;
                Log("Boot start");
                _listener = new TcpListener(IPAddress.Loopback, Port);
                _listener.Server.SetSocketOption(SocketOptionLevel.Socket, SocketOptionName.ReuseAddress, true);
                _listener.Start();
                Log("listening " + Port);
                var t = new Thread(AcceptLoop) { IsBackground = true, Name = "AIBridgeAccept" };
                t.Start();
                _started = true;
            }
            catch (Exception e)
            {
                try { _listener?.Stop(); } catch { }
                _started = false;
                Log("BOOT EX " + e.GetType().Name + ": " + e.Message);
            }
        }

        // 不用 lambda、不用嵌套类：Cecil 合并时这两类都容易出问题。
        static readonly Queue<TcpClient> _pending = new Queue<TcpClient>();

        static void AcceptLoop()
        {
            while (true)
            {
                try
                {
                    var c = _listener.AcceptTcpClient();
                    lock (_pending) { _pending.Enqueue(c); }
                    var th = new Thread(ServeWorkerEntry) { IsBackground = true };
                    th.Start();
                }
                catch (Exception e) { Log("accept EX " + e.Message); }
            }
        }

        static void ServeWorkerEntry()
        {
            TcpClient c = null;
            lock (_pending) { if (_pending.Count > 0) c = _pending.Dequeue(); }
            if (c == null) return;
            Serve(c);
        }

        // One newline-terminated UTF-8 request per connection. TCP may split a line
        // anywhere, including inside a multi-byte character; decode only after the LF.
        static string ReadRequest(Stream stream)
        {
            using (var bytes = new MemoryStream())
            {
                while (bytes.Length <= (1 << 20))
                {
                    int value = stream.ReadByte();
                    if (value < 0)
                    {
                        if (bytes.Length == 0) return null; // readiness probe
                        throw new InvalidDataException("request must end with newline");
                    }
                    if (value == '\n') return new UTF8Encoding(false, true).GetString(bytes.ToArray()).Trim();
                    bytes.WriteByte((byte)value);
                }
                throw new InvalidDataException("request exceeds 1 MiB");
            }
        }

        static void Serve(TcpClient client)
        {
            var lines = new List<string>();
            try
            {
                var stream = client.GetStream();
                stream.ReadTimeout = 20000;
                stream.WriteTimeout = 20000;
                string resp;
                try
                {
                    var req = ReadRequest(stream);
                    if (req == null) return;
                    lines.Add("req=" + req);
                    // ping is a transport probe and never touches Godot. It must still
                    // work when a native startup alert temporarily blocks the frame loop.
                    resp = req == "ping" ? "pong\n" : RunOnMain(req);
                }
                catch (Exception e) { resp = "ERR " + e.GetType().Name + ": " + e.Message + "\n"; }

                lines.Add("respLen=" + resp.Length);
                var bytes = Encoding.UTF8.GetBytes(resp);
                stream.Write(bytes, 0, bytes.Length);
                stream.Flush();
                lines.Add("written");
            }
            catch (Exception e) { lines.Add("EX " + e.GetType().Name + ": " + e.Message); }
            finally
            {
                Dump(lines);
                try { client.Close(); } catch { }
            }
        }

        static void Dump(List<string> lines)
        {
            try { System.IO.File.AppendAllText(LogPath, "  [serve] " + string.Join(" | ", lines) + "\n"); } catch { }
        }

        static string RunOnMain(string req, int timeoutMs = 12000)
        {
            // Only network worker threads wait. A timed-out queued request must never
            // execute later when an alert is dismissed (especially a stale click/reset).
            lock (_lock)
            {
                int id = ++_seq;
                _waiting.Add(id);
                _reqs.Enqueue(id + "\u0001" + req);
                var until = DateTime.UtcNow.AddMilliseconds(timeoutMs);
                try
                {
                    while (true)
                    {
                        string response;
                        if (_resps.TryGetValue(id, out response)) return response;
                        var remaining = until - DateTime.UtcNow;
                        if (remaining <= TimeSpan.Zero) return "ERR timeout: main thread pump not running\n";
                        System.Threading.Monitor.Wait(_lock, remaining);
                    }
                }
                finally
                {
                    _waiting.Remove(id);
                    _resps.Remove(id);
                }
            }
        }

        /// Called by injected _Process hooks on the game thread. Process at most one
        /// live command per frame so scene changes can complete before another request.
        public static void Pump()
        {
            if (_mainThreadId != 0 && Thread.CurrentThread.ManagedThreadId != _mainThreadId)
            {
                Log("ignored pump on a non-game thread");
                return;
            }
            try
            {
                string req = null;
                int id = 0;
                lock (_lock)
                {
                    int queued = _reqs.Count;
                    while (queued-- > 0)
                    {
                        var item = _reqs.Dequeue();
                        int split = item.IndexOf('\u0001');
                        id = int.Parse(item.Substring(0, split));
                        if (!_waiting.Contains(id)) continue;
                        req = item.Substring(split + 1);
                        break;
                    }
                }
                if (req == null) return;
                string resp;
                try { resp = Cmd(req); }
                catch (Exception e) { resp = "ERR " + e.GetType().Name + ": " + e.Message + "\n"; }
                lock (_lock)
                {
                    if (_waiting.Contains(id)) _resps[id] = resp;
                    System.Threading.Monitor.PulseAll(_lock);
                }
            }
            catch (Exception e) { Log("pump EX " + e.Message); }
        }

        static string Cmd(string req)
        {
            var p = req.Split(new[] { ' ', '\n', '\r', '\t' }, StringSplitOptions.RemoveEmptyEntries);
            if (p.Length == 0) return "ERR empty\n";
            var name = p[0].ToLowerInvariant();

            // 刻意不用 switch(string)：编译器会为它生成 <PrivateImplementationDetails>
            // 里的字符串哈希表字段，Cecil 合并后容易解析失败。if/else 没有这个问题。
            if (name == "ping") return "pong\n";
            if (name == "nodes") return ListRootChildren();
            if (name == "scene") return SceneInfo();
            if (name == "dismiss") return DismissAlert();
            if (name == "gom") return GoMenu();
            if (name == "startup") return StartupInfo();
            if (name == "clickinfo") return ClickInfo();
            if (name == "rawstate") return RawStateDump();
            if (name == "forceredraw") return ForceRedraw();
            if (name == "reset") return ResetBoard();
            if (name == "hint") return GetHint();
            if (name == "hint1") return GetHintOneStep();
            if (name == "rules") return Rules();
            if (name == "nativehint") return NativeHint();
            if (name == "leakcheck") return LeakCheck();
            if (name == "sets") return ListSetKeys();
            if (name == "forceset") return ForceSet(p.Length > 1 ? p[1] : "",
                                                     p.Length > 2 ? int.Parse(p[2]) : -1);
            if (name == "play2") return PlayViaMenu(p.Length > 1 ? p[1] : "");
            if (name == "finish") return FinishLevel();
            if (name == "autofinish") return AutoFinishLevel();
            if (name == "options") return DumpOptions();
            if (name == "imperfect") return DumpImperfect();
            if (name == "perfect") return DumpPerfect(p.Length > 1 ? p[1] : null);
            if (name == "rawcells") return RawCells();
            if (name == "version") return GameVersion();
            if (name == "clickdebug") return ClickDebug(p);
            if (name == "tree") return DumpTree();
            if (name == "state") return DumpState();
            if (name == "view") return DumpView();
            if (name == "gridinfo") return GridInfo();
            if (name == "playerinfo") return PlayerInfo();
            if (name == "introspect") return Introspect(p.Length > 1 ? p[1] : "Player");
            if (name == "levels") return ListLevels(p.Length > 1 ? p[1] : "");
            if (name == "puzzles") return ListPuzzles(p.Length > 1 ? p[1] : "",
                                                      p.Length > 2 ? int.Parse(p[2]) : 20);
            if (name == "setinfo") return SetInfo(p.Length > 1 ? p[1] : "",
                                                   p.Length > 2 ? int.Parse(p[2]) : 12);
            if (name == "play") return PlayLevel(p.Length > 1 ? p[1] : "");
            if (name == "click") return ClickSafe(p);
            if (name == "clickjson") return ClickJson(string.Join(" ", p, 1, p.Length - 1));
            if (name == "flag") return Flag(p);
            if (name == "menu") return ReturnToMenu();
            return "ERR unknown " + p[0] + "\n";
        }

        static SceneTree Tree { get { return Engine.GetMainLoop() as SceneTree; } }

        // 缓存：_Ready 时抓一次场景树入口，后续不再依赖 Engine.GetMainLoop 的线程安全性
        static Node _rootCache;

        public static void CacheRoot()
        {
            try
            {
                var t = Engine.GetMainLoop() as SceneTree;
                if (t != null) _rootCache = t.Root;
                Log("root cached: " + (_rootCache != null));
            }
            catch (Exception e) { Log("cache root EX " + e.Message); }
        }

        static Node Root
        {
            get
            {
                if (_rootCache != null && Godot.Object.IsInstanceValid(_rootCache)) return _rootCache;
                try
                {
                    var t = Engine.GetMainLoop() as SceneTree;
                    if (t != null) _rootCache = t.Root;
                }
                catch { }
                return _rootCache;
            }
        }

        static Node FindByName(Node root, string name)
        {
            if (root == null) return null;
            if (root.GetName() == name) return root;
            foreach (var c in root.GetChildren())
            {
                var r = FindByName(c as Node, name);
                if (r != null) return r;
            }
            return null;
        }

        /// 当前场景的根节点（ChangeScene 后 Menu/Player 挂在这里，不在 root 的直接子节点里）
        static Node CurrentScene
        {
            get
            {
                try
                {
                    var t = Engine.GetMainLoop() as SceneTree;
                    if (t != null) return t.CurrentScene;
                }
                catch { }
                return null;
            }
        }

        /// 全场景搜索：先找当前场景，再退回 root
        static Node FindAnywhere(string name)
        {
            var s = CurrentScene;
            if (s != null)
            {
                var n = FindByName(s, name);
                if (n != null) return n;
            }
            return FindByName(Root, name);
        }

        static string ListRootChildren()
        {
            var r = Root;
            if (r == null) return "ERR no tree\n";
            var sb = new StringBuilder();
            foreach (var c in r.GetChildren())
            {
                var n = c as Node;
                if (n == null) continue;
                sb.Append(n.GetName()).Append(" [").Append(n.GetType().FullName).Append("]\n");
            }
            return sb.ToString();
        }

        /// 诊断 Startup 的进度计数器
        static string StartupInfo()
        {
            var sb = new StringBuilder();
            try
            {
                var st = FindAnywhere("Startup");
                if (st == null) return "no Startup\n";
                var ty = st.GetType();
                foreach (var fn in new[] { "renderedFrames", "openingMenu" })
                {
                    var f = ty.GetField(fn, BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                    if (f != null) sb.Append(fn).Append('=').Append(f.GetValue(st)).Append('\n');
                }
                sb.Append("visible=").Append((st as CanvasItem)?.Visible).Append('\n');
            }
            catch (Exception e) { sb.Append("EX ").Append(e.Message).Append('\n'); }
            return sb.ToString();
        }

        /// 跳过卡住的 Startup，直接切到主菜单场景
        static string GoMenu()
        {
            var sb = new StringBuilder();
            try
            {
                var t = Engine.GetMainLoop() as SceneTree;
                if (t == null) return "ERR no tree\n";
                var err = t.ChangeScene("res://Menu.tscn");
                sb.Append("ChangeScene=").Append(err).Append('\n');
                InvalidateRound();
                sb.Append("note=scene change requested; poll scene/view on subsequent frames\n");
                var cs = t.CurrentScene;
                sb.Append("now=").Append(cs == null ? "null" : cs.GetName()).Append('\n');
            }
            catch (Exception e) { sb.Append("EX ").Append(e.GetType().Name).Append(": ").Append(e.Message).Append('\n'); }
            return sb.ToString();
        }

        /// 关掉模态告警框：它会把 Godot 主循环卡住
        static string DismissAlert()
        {
            var mb = FindAnywhere("MessageBoxOverlay");
            if (mb == null) return "no MessageBoxOverlay\n";
            var sb = new StringBuilder();
            try
            {
                var ty = mb.GetType();
                sb.Append("type=").Append(ty.FullName).Append('\n');

                // 把控件树里的文本都打出来，先看清告警内容
                AppendTexts(mb, sb, 0);

                // 隐藏遮罩（游戏内节点，非原生弹窗）
                if (mb is CanvasItem ci) { ci.Visible = false; sb.Append("hidden\n"); }
            }
            catch (Exception e) { sb.Append("EX ").Append(e.Message).Append('\n'); }
            return sb.ToString();
        }

        static void AppendTexts(Node n, StringBuilder sb, int depth)
        {
            if (depth > 4) return;
            var pad = new string(' ', depth * 2);
            var lb = n as Label;
            if (lb != null) sb.Append(pad).Append("Label: ").Append(lb.Text).Append('\n');
            var rl = n as RichTextLabel;
            if (rl != null) sb.Append(pad).Append("RichText: ").Append(rl.Text).Append('\n');
            var le = n as LineEdit;
            if (le != null) sb.Append(pad).Append("LineEdit: ").Append(le.Text).Append('\n');
            foreach (var c in n.GetChildren()) AppendTexts(c as Node, sb, depth + 1);
        }

        static string SceneInfo()
        {
            var sb = new StringBuilder();
            try
            {
                var t = Engine.GetMainLoop() as SceneTree;
                if (t == null) return "ERR no tree\n";
                var cs = t.CurrentScene;
                sb.Append("currentScene=").Append(cs == null ? "null" : cs.GetName() + " [" + cs.GetType().FullName + "]").Append('\n');
                sb.Append("rootChildren=").Append(t.Root.GetChildCount()).Append('\n');
                sb.Append("paused=").Append(t.Paused).Append('\n');
                if (cs != null)
                {
                    sb.Append("sceneChildren=").Append(cs.GetChildCount()).Append('\n');
                    foreach (var c in cs.GetChildren())
                    {
                        var n = c as Node;
                        if (n != null) sb.Append("  ").Append(n.GetName()).Append(" [").Append(n.GetType().Name).Append("]\n");
                    }
                }
            }
            catch (Exception e) { sb.Append("EX ").Append(e.GetType().Name).Append(": ").Append(e.Message).Append('\n'); }
            return sb.ToString();
        }

        static string DumpTree()
        {
            var r = Root;
            if (r == null) return "ERR no tree\n";
            var sb = new StringBuilder();
            Walk(r, 0, sb, 4);
            return sb.ToString();
        }

        static void Walk(Node n, int d, StringBuilder sb, int max)
        {
            if (d > max) return;
            sb.Append(new string(' ', d * 2)).Append(n.GetName()).Append(" [").Append(n.GetType().Name).Append("]\n");
            foreach (var c in n.GetChildren()) Walk(c as Node, d + 1, sb, max);
        }

        static Node GetPlayer()
        {
            return FindAnywhere("Player");
        }

        /// 取 PuzzleGrid（保证 Solver 已就绪）。
        /// 注意：本方法运行在主线程（由 _Process 泵驱动），
        /// **绝不能 Thread.Sleep 等 Solver** —— 那样会阻塞 Godot 帧循环，
        /// Solver 反而永远初始化不完（会造成死锁）。
        /// 所以这里只做一次检查，等待交给上层（MCP 侧轮询）。
        static Node GetGridReady(int timeoutMs = 0)
        {
            var g = GetGrid();
            if (g == null) return null;
            var sv = g.GetType().GetProperty("Solver")?.GetValue(g);
            if (sv == null) return null;
            return g;
        }

        static Node GetGrid()
        {
            // 依次尝试：Player 子树 -> 当前场景全树 -> 根全树
            var player = FindAnywhere("Player");
            if (player != null)
            {
                var g = FindByName(player, "PuzzleGrid");
                if (g != null) return g;
            }
            var g2 = FindAnywhere("PuzzleGrid");
            if (g2 != null) return g2;
            // 兜底：按类型找（2 代可能改了节点名）
            var scene = CurrentScene;
            if (scene != null)
            {
                var byType = FindByTypeName(scene, "PuzzleGrid");
                if (byType != null) return byType;
            }
            return FindByTypeName(Root, "PuzzleGrid");
        }

        static Node FindByTypeName(Node root, string typeName)
        {
            if (root == null) return null;
            var t = root.GetType();
            if (t.Name == typeName || (t.FullName != null && t.FullName.EndsWith("." + typeName))) return root;
            foreach (var c in root.GetChildren())
            {
                var r = FindByTypeName(c as Node, typeName);
                if (r != null) return r;
            }
            return null;
        }

        /// 调用 Solver 上接受「棋盘数组」的方法，自动适配两代类型与参数顺序。
        /// 1 代 Click(char[,] state, int x, int y, bool setFlag, bool revealQuestion)
        /// 2 代 Click(string[,] state, int x, int y, ...) —— 参数个数/顺序可能不同，
        ///       所以按类型依次消费传入的 extraArgs，而不是按位置硬塞。
        static object InvokeWithState(object solver, string methodName, object grid, object[] extraArgs)
        {
            var ty = solver.GetType();
            var sp = grid.GetType().GetProperty("State");
            var raw = sp.GetValue(grid);

            foreach (var m in ty.GetMethods())
            {
                if (m.Name != methodName) continue;
                var ps = m.GetParameters();
                if (ps.Length == 0) continue;
                if (!ps[0].ParameterType.IsInstanceOfType(raw)) continue;

                var args = new object[ps.Length];
                args[0] = raw;
                var pool = new List<object>(extraArgs);
                for (int i = 1; i < ps.Length; i++)
                {
                    var want = ps[i].ParameterType;
                    int pick = -1;
                    for (int k = 0; k < pool.Count; k++)
                    {
                        if (pool[k] != null && want.IsInstanceOfType(pool[k])) { pick = k; break; }
                    }
                    if (pick >= 0)
                    {
                        args[i] = pool[pick];
                        pool.RemoveAt(pick);
                    }
                    else if (ps[i].HasDefaultValue) args[i] = ps[i].DefaultValue;
                    else if (want == typeof(bool)) args[i] = false;
                    else if (want == typeof(int)) args[i] = 0;
                    else args[i] = null;
                }
                return m.Invoke(solver, args);
            }
            return null;
        }

        /// 读取棋盘状态，兼容两代：
        ///   1 代 PuzzleGrid.State 是 char[,]
        ///   2 代 PuzzleGrid.State 是 string[,]（每格可能是多字符线索）
        /// 读出 State，并统一成「[列, 行]」索引（即返回的数组是 [x, y]，x=列，y=行）。
        ///
        /// 游戏内部的 State 是 [行, 列]（见 MinesweeperSolver 构造函数：
        /// SizeX = problem.GetLength(0)，而 _Draw 用 PaintCell(i,j) 画在 (j,i)），
        /// 所以 char[,] 要转置一次，才能让调用方按 [x,y] 取值。
        static string[,] ReadStateAsStrings(object grid, out int w, out int h)
        {
            w = h = 0;
            var ty = grid.GetType();
            var sp = ty.GetProperty("State");
            if (sp == null) return null;
            var raw = sp.GetValue(grid);
            if (raw == null) return null;

            if (raw is string[,] s2)
            {
                // 2 代：约定与 1 代一致，[0]=行 [1]=列，同样转置
                int rows = s2.GetLength(0), cols = s2.GetLength(1);
                w = cols; h = rows;
                var o = new string[w, h];
                for (int r = 0; r < rows; r++)
                    for (int c = 0; c < cols; c++)
                        o[c, r] = s2[r, c];
                return o;
            }
            if (raw is char[,] c2)
            {
                int rows = c2.GetLength(0), cols = c2.GetLength(1);
                w = cols; h = rows;
                var o = new string[w, h];
                for (int r = 0; r < rows; r++)
                    for (int c = 0; c < cols; c++)
                        o[c, r] = c2[r, c].ToString();
                return o;
            }
            return null;
        }

        static string DumpState()
        {
            var grid = GetGrid();
            if (grid == null) return "ERR no PuzzleGrid (not inside a level)\n";
            var ty = grid.GetType();
            var sb = new StringBuilder();
            var fp = ty.GetProperty("FileName");
            if (fp != null) sb.Append("id=").Append(fp.GetValue(grid)).Append('\n');
            int w, h;
            var cells = ReadStateAsStrings(grid, out w, out h);
            if (cells == null) return sb.Append("ERR state null\n").ToString();
            sb.Append("size=").Append(w).Append('x').Append(h).Append('\n');
            for (int y = 0; y < h; y++)
            {
                for (int x = 0; x < w; x++)
                {
                    var c = cells[x, y];
                    sb.Append(string.IsNullOrEmpty(c) ? "#" : c);
                    sb.Append(' ');
                }
                sb.Append('\n');
            }
            return sb.ToString();
        }

        /// 玩家视角的完整可读棋盘。
        /// State 里只有 #/O/F/Q 这些翻开状态，线索数字**不在** State 里，
        /// 要像游戏渲染那样用 Solver.GetClueNumber 算出来。
        /// 本方法产出的内容 = 人类在屏幕上能看到的全部信息。
        static string DumpView()
        {
            var grid = GetGridReady();
            if (grid == null)
            {
                return GetGrid() == null
                    ? "ERR no PuzzleGrid (not inside a level)\n"
                    : "ERR solver not ready\n";
            }
            var ty = grid.GetType();
            var solver = ty.GetProperty("Solver")?.GetValue(grid);
            if (solver == null) return "ERR no solver\n";
            var solverType = solver.GetType();
            var metaInfo = solverType.GetProperty("MetaInfo")?.GetValue(solver) as string ?? "";
            var hashTagRule = metaInfo.Contains("[#']") ? "[#']" :
                              metaInfo.Contains("[#]") ? "[#]" : null;
            System.Collections.IDictionary clueTagMap = null;
            if (hashTagRule != null)
            {
                var mapName = hashTagRule == "[#']" ? "CLUE_TAGS_EXTRA" : "CLUE_TAGS";
                var mapField = ty.GetField(mapName, BindingFlags.Public | BindingFlags.Static);
                clueTagMap = mapField?.GetValue(null) as System.Collections.IDictionary;
            }
            int sw, sh;
            var stateS = ReadStateAsStrings(grid, out sw, out sh);
            if (stateS == null) return "ERR no State\n";

            var sb = new StringBuilder();
            var fp = ty.GetProperty("FileName");
            if (fp != null) sb.Append("id=").Append(fp.GetValue(grid)).Append('\n');

            ObserveRound(grid);
            sb.Append("round_id=").Append(_roundId).Append('\n');
            int w = sw, h = sh;
            sb.Append("size=").Append(w).Append('x').Append(h).Append('\n');

            var details = new StringBuilder();
            for (int y = 0; y < h; y++)
            {
                var line = new StringBuilder();
                for (int x = 0; x < w; x++)
                {
                    var c = stateS[x, y];
                    if (string.IsNullOrEmpty(c)) c = "#";
                    char clueCode = c.Length == 1 ? char.ToUpperInvariant(c[0]) : '\0';
                    bool clueVisible = c.Length == 1 && c != "#" && c != "Q" && c != "F";

                    if (c.StartsWith("Q")) c = "Q";
                    else if (c.StartsWith("F")) c = "F";
                    else if (c.StartsWith("#")) c = "#";
                    else if (c.Length > 1)
                    {
                        // 2 代线索可能带规则前缀（如 "V2"）。
                        // 网格里压成 1 个字符保证对齐，完整内容放到下面的 clues 段。
                        details.Append("clue ").Append(x).Append(',').Append(y)
                               .Append('=').Append(c).Append('\n');
                        c = "?";
                    }
                    else
                    {
                        // 1 代：State 里该格是 'O' 等标记，线索数字要用 GetClueNumber 算
                        var clueM = solver.GetType().GetMethod("GetClueNumber");
                        var rawState = ty.GetProperty("State")?.GetValue(grid);
                        if (clueM != null && rawState is char[,] cs2)
                        {
                            try
                            {
                                // cs2 是未转置的原始 State（游戏原生 [行,列]），本循环 x=列 y=行
                                var r = clueM.Invoke(solver, new object[] { cs2, y, x });
                                if (r is int n && n != int.MinValue)
                                {
                                    if (n >= 0 && n <= 9) c = ((char)('0' + n)).ToString();
                                    else
                                    {
                                        // 大于 9 或带符号的线索需要完整内容。
                                        details.Append("clue ").Append(x).Append(',').Append(y)
                                               .Append('=').Append(n).Append('\n');
                                        c = "?";
                                    }
                                }
                            }
                            catch { }
                        }
                        if (c == "O") c = "_";

                        // [W]/[S]/[R] 这类「数墙」变体：线索是周围 8 格里
                        // 每段连续雷的长度列表，一格可能有好几个数字（"1 1"、"1 1\n2"）。
                        // 渲染逻辑在 PuzzleGrid.PaintCell 里，用 TapaTemplate 的静态表算出来。
                        if (c == "T" || c == "S" || c == "R")
                        {
                            // 这里 x=列 y=行，而游戏内部索引是 [行,列]，所以反过来传
                            var txt = TapaClueText(solver, y, x, c);
                            if (!string.IsNullOrEmpty(txt))
                            {
                                // 网格里放不下，压成 1 个字符，真值进 clues 段
                                details.Append("clue ").Append(x).Append(',').Append(y)
                                       .Append('=').Append(txt.Replace("\n", "|")).Append('\n');
                            }
                        }
                    }
                    if (clueTagMap != null && clueVisible && clueCode != '\0')
                    {
                        var clueTag = clueTagMap[clueCode] as string;
                        if (clueTag != null)
                            details.Append("clue-rule ").Append(x).Append(',').Append(y)
                                   .Append('=').Append(clueTag).Append(";code=")
                                   .Append(clueCode).Append('\n');
                    }
                    line.Append(c);
                }
                sb.Append(line).Append('\n');
            }
            sb.Append("legend: # 未翻开 | _ 已翻开无线索 | F 旗 | Q 问号 | 数字 线索")
              .Append(" | T/S/R 数墙线索(真值见 clues 段) | ? 见 clues 段\n");
            if (details.Length > 0) sb.Append(details);
            return sb.ToString();
        }

        /// 还原 [W]/[S]/[R] 变体的线索文本。
        ///
        /// 游戏在 PuzzleGrid.PaintCell 里这样算：
        ///   1) 按周围 8 格（TapaTemplate.CellX/CellY 固定顺序）是否有雷，
        ///      拼出一个 8 位掩码；
        ///   2) 用掩码去查静态表：
        ///        'T' -> TapaStrings[mask]        "1 1"、"1 1\n2"（每段连续雷的长度）
        ///        'S' -> TapaNumberCount[mask]    段的个数
        ///        'R' -> TapaLargestNumber[mask]  最长一段
        /// 注意这些表在 MinesweeperAnalyzer.dll 的 MinesweeperAnalyzer.TapaTemplate 里。
        /// 参数 row/col 是游戏原生索引（[行, 列]）。
        static string TapaClueText(object solver, int row, int col, string kind)
        {
            try
            {
                var t = FindType("TapaTemplate");
                if (t == null) return null;

                var cx = t.GetProperty("CellX", BindingFlags.Public | BindingFlags.Static)?.GetValue(null, null) as int[];
                var cy = t.GetProperty("CellY", BindingFlags.Public | BindingFlags.Static)?.GetValue(null, null) as int[];
                if (cx == null || cy == null) return null;

                var hasMine = solver.GetType().GetMethod("CellHasMine");
                if (hasMine == null) return null;

                // 严格照抄游戏 PaintCell：
                //     int num5 = i + TapaTemplate.CellX[num4];   // i 是行
                //     int num6 = j + TapaTemplate.CellY[num4];   // j 是列
                //     if (Solver.CellsXYDict.Contains((num5, num6)) && Solver.CellHasMine(num5, num6))
                //         mask |= 1 << num4;
                // 注意：这里必须用 CellsXYDict 判断「格子在不在盘面上」，
                // 不能用矩形边界——有些变体的盘面是带空洞的，空格不算格子，
                // 当成非雷会算错连续段。
                var dictObj = solver.GetType().GetProperty("CellsXYDict")?.GetValue(solver)
                              as System.Collections.IEnumerable;

                int mask = 0;
                for (int i = 0; i < cx.Length; i++)
                {
                    int nr = row + cx[i], nc = col + cy[i];
                    if (dictObj != null && !TupleSetContains(dictObj, nr, nc))
                        continue;
                    bool m = false;
                    try { m = (bool)hasMine.Invoke(solver, new object[] { nr, nc }); }
                    catch { continue; }
                    if (m) mask |= 1 << i;
                }

                if (kind == "S")
                {
                    var a = t.GetProperty("TapaNumberCount", BindingFlags.Public | BindingFlags.Static)?.GetValue(null, null) as int[];
                    if (a != null && mask < a.Length) return a[mask].ToString();
                    return null;
                }
                if (kind == "R")
                {
                    var a = t.GetProperty("TapaLargestNumber", BindingFlags.Public | BindingFlags.Static)?.GetValue(null, null) as int[];
                    if (a != null && mask < a.Length) return a[mask].ToString();
                    return null;
                }
                var arr = t.GetProperty("TapaStrings", BindingFlags.Public | BindingFlags.Static)?.GetValue(null, null) as string[];
                if (arr != null && mask < arr.Length) return arr[mask];
                return null;
            }
            catch { return null; }
        }

        /// 判断 HashSet<(int,int)> 里是否含某个坐标。
        /// CellsXYDict 的元素是 ValueTuple<int,int>，装箱后不能直接用 Contains，
        /// 这里按字段拆开比较，避开 ValueTuple 相等性在反射下的坑。
        static bool TupleSetContains(System.Collections.IEnumerable set, int a, int b)
        {
            foreach (var item in set)
            {
                if (item == null) continue;
                var t = item.GetType();
                if (!t.IsValueType || !t.Name.StartsWith("ValueTuple")) continue;
                var f1 = t.GetField("Item1");
                var f2 = t.GetField("Item2");
                if (f1 == null || f2 == null) continue;
                var v1 = f1.GetValue(item);
                var v2 = f2.GetValue(item);
                if (v1 is int i1 && v2 is int i2 && i1 == a && i2 == b) return true;
            }
            return false;
        }

        static string GridInfo()
        {
            var grid = GetGrid();
            if (grid == null) return "ERR no grid\n";
            var ty = grid.GetType();
            var sb = new StringBuilder();
            sb.Append("type=").Append(ty.FullName).Append('\n');
            foreach (var pr in ty.GetProperties(BindingFlags.Instance | BindingFlags.Public | BindingFlags.DeclaredOnly))
            {
                object v = null;
                try { v = pr.GetValue(grid); } catch { }
                sb.Append("  P ").Append(pr.PropertyType.Name).Append(' ').Append(pr.Name);
                if (v != null && !(v is char[,]) && !(v is string s2 && s2.Length > 200)) sb.Append(" = ").Append(v);
                sb.Append('\n');
            }
            return sb.ToString();
        }

        static string PlayerInfo()
        {
            var player = GetPlayer();
            if (player == null) return "ERR no Player\n";
            var ty = player.GetType();
            var sb = new StringBuilder();
            sb.Append("type=").Append(ty.FullName).Append('\n');
            foreach (var f in ty.GetFields(BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic))
            {
                object v = null;
                try { v = f.GetValue(player); } catch { }
                sb.Append("  F ").Append(f.FieldType.Name).Append(' ').Append(f.Name);
                if (v != null && !(v is Node) && !(v is string s2 && s2.Length > 120)) sb.Append(" = ").Append(v);
                sb.Append('\n');
            }
            return sb.ToString();
        }

        static string Introspect(string name)
        {
            var target = FindAnywhere(name);
            if (target == null) return "ERR node " + name + " not found\n";
            var ty = target.GetType();
            var sb = new StringBuilder();
            sb.Append("node=").Append(target.GetName()).Append(" type=").Append(ty.FullName).Append('\n');
            foreach (var f in ty.GetFields(BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly))
                sb.Append("  F ").Append(f.FieldType.Name).Append(' ').Append(f.Name).Append('\n');
            foreach (var pr in ty.GetProperties(BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly))
                sb.Append("  P ").Append(pr.PropertyType.Name).Append(' ').Append(pr.Name).Append('\n');
            foreach (var m in ty.GetMethods(BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly))
            {
                if (m.IsSpecialName) continue;
                var pars2 = m.GetParameters();
                var nb = new StringBuilder();
                for (int i = 0; i < pars2.Length; i++)
                {
                    if (i > 0) nb.Append(", ");
                    nb.Append(pars2[i].ParameterType.Name).Append(' ').Append(pars2[i].Name);
                }
                sb.Append("  M ").Append(m.ReturnType.Name).Append(' ').Append(m.Name).Append('(').Append(nb).Append(")\n");
            }
            return sb.ToString();
        }

        // ---- 关卡导航 ----

        /// 诊断：打印某个集合键下的实际 puzzle 列表（前 N 个）。
        /// 用于排查「集合键找到了，但取出来的 ID 是别的变体」这类问题。
        static string SetInfo(string setName, int limit)
        {
            var sb = new StringBuilder();
            try
            {
                var lm = FindType("LevelManager");
                var prop = lm?.GetProperty("LevelSets",
                    BindingFlags.Public | BindingFlags.Static | BindingFlags.NonPublic);
                var dict = prop?.GetValue(null, null) as System.Collections.IDictionary;
                if (dict == null) return "ERR no LevelSets\n";

                var keys = new object[dict.Count];
                dict.Keys.CopyTo(keys, 0);

                object target = null;
                string foundKey = null;
                foreach (var k in keys)
                {
                    if ((k as string) == setName) { target = dict[k]; foundKey = k as string; break; }
                }
                if (target == null)
                {
                    sb.Append("ERR key not found: ").Append(setName).Append('\n');
                    return sb.ToString();
                }
                sb.Append("key=").Append(foundKey).Append('\n');
                sb.Append("type=").Append(target.GetType().FullName).Append('\n');

                var plist = target.GetType().GetProperty("Puzzles")?.GetValue(target)
                            as System.Collections.IList;
                if (plist == null) return sb.Append("ERR no Puzzles\n").ToString();
                sb.Append("count=").Append(plist.Count).Append('\n');

                int n = 0;
                for (int i = 0; i < plist.Count && n < limit; i++)
                {
                    var nm = plist[i]?.GetType().GetProperty("Name")?.GetValue(plist[i]) as string;
                    sb.Append("  [").Append(i).Append("] ").Append(nm ?? "null").Append('\n');
                    n++;
                }
            }
            catch (Exception e) { sb.Append("EX ").Append(e.Message).Append('\n'); }
            return sb.ToString();
        }

        /// 列出某个集合下的具体关卡 ID（用于按 ID 精确进入，便于测试换盘面）。
        static string ListPuzzles(string filter, int limit)
        {
            var sb = new StringBuilder();
            try
            {
                var dbType = FindType("PuzzleDatabase");
                if (dbType == null) return "ERR no PuzzleDatabase\n";
                var f = dbType.GetField("PuzzleDict",
                    BindingFlags.Public | BindingFlags.Static | BindingFlags.NonPublic);
                var dict = f?.GetValue(null) as System.Collections.IDictionary;
                if (dict == null) return "ERR PuzzleDict null\n";

                var keys = new List<string>();
                foreach (var keyObj in dict.Keys)
                {
                    var id = keyObj as string;
                    if (string.IsNullOrEmpty(id)) continue;
                    if (filter.Length > 0
                        && id.IndexOf(filter, StringComparison.OrdinalIgnoreCase) < 0) continue;
                    keys.Add(id);
                }
                keys.Sort(StringComparer.Ordinal);
                sb.Append("count=").Append(keys.Count).Append('\n');
                int n = 0;
                foreach (var id in keys)
                {
                    if (n >= limit) break;
                    sb.Append(id).Append('\n');
                    n++;
                }
            }
            catch (Exception e) { sb.Append("EX ").Append(e.Message).Append('\n'); }
            return sb.ToString();
        }

        static string ListLevels(string filter)
        {
            var sb = new StringBuilder();
            try
            {
                // 关卡集名来自谜题 ID 的方括号前缀，例如 [C][T]7x7-20-10013 → [C][T]
                // 直接扫 PuzzleDatabase.PuzzleDict 最可靠（LevelManager.LevelSets 在菜单未初始化时是空的）
                var dbType = FindType("PuzzleDatabase");
                if (dbType == null) return "ERR no PuzzleDatabase type\n";
                var f = dbType.GetField("PuzzleDict", BindingFlags.Public | BindingFlags.Static | BindingFlags.NonPublic);
                if (f == null) return "ERR no PuzzleDict field\n";
                var dict = f.GetValue(null) as System.Collections.IDictionary;
                if (dict == null) return "ERR PuzzleDict null\n";

                var prefixes = new Dictionary<string, int>();
                // 快照键，避免枚举中被修改
                var keys = new List<object>();
                foreach (System.Collections.DictionaryEntry e in dict) keys.Add(e.Key);
                foreach (var keyObj in keys)
                {
                    var id = keyObj as string;
                    if (string.IsNullOrEmpty(id)) continue;
                    // 1 代 id 形如 "[Q]7x7-20-12509"，集合键是 "[Q]7x7"
                    // 2 代同形。这里按「方括号前缀 + 尺寸」归组，两代都正确。
                    var grp = ExtractPrefix(id);
                    if (grp == null) continue;
                    var m = System.Text.RegularExpressions.Regex.Match(id, @"^\s*((?:\[[^\]]*\])+)(\d+)x(\d+)");
                    if (m.Success) grp = m.Groups[1].Value + m.Groups[2].Value + "x" + m.Groups[3].Value;
                    if (filter.Length > 0 && grp.IndexOf(filter, StringComparison.OrdinalIgnoreCase) < 0) continue;
                    if (!prefixes.ContainsKey(grp)) prefixes[grp] = 0;
                    prefixes[grp]++;
                }

                foreach (var kv in prefixes)
                    sb.Append(kv.Key).Append("  (").Append(kv.Value).Append(")\n");
                sb.Append("count=").Append(prefixes.Count).Append('\n');
            }
            catch (Exception e) { sb.Append("EX ").Append(e.GetType().Name).Append(": ").Append(e.Message).Append('\n'); }
            return sb.ToString();
        }

        /// "[C][T]7x7-20-10013" -> "[C][T]"
        static string ExtractPrefix(string id)
        {
            if (id.Length == 0 || id[0] != '[') return null;
            int pos = 0;
            while (pos < id.Length && id[pos] == '[')
            {
                int close = id.IndexOf(']', pos);
                if (close < 0) return null;
                pos = close + 1;
            }
            return id.Substring(0, pos);
        }

        static Type FindType(string simpleName)
        {
            var asms = AppDomain.CurrentDomain.GetAssemblies();
            for (int i = 0; i < asms.Length; i++)
            {
                Type[] types;
                try { types = asms[i].GetTypes(); } catch { continue; }
                for (int j = 0; j < types.Length; j++)
                    if (types[j].Name == simpleName) return types[j];
            }
            return null;
        }

        static string PlayLevel(string id)
        {
            var sb = new StringBuilder();
            try
            {
                var menu = FindAnywhere("Menu");
                var player = FindAnywhere("Player");

                if (player != null && id.IndexOf("-", StringComparison.Ordinal) >= 0)
                {
                    var sm = player.GetType().GetMethod("SelectLevel", new[] { typeof(string) });
                    if (sm != null)
                    {
                        var ok = sm.Invoke(player, new object[] { id });
                        sb.Append("select=").Append(ok).Append('\n');
                        if (ok is bool selected && selected) InvalidateRound();
                        return sb.Append(DumpView()).ToString();
                    }
                }

                if (menu == null) return sb.Append("ERR no Menu (still on Startup?)\n").ToString();
                var pm = menu.GetType().GetMethod("Play", new[] { typeof(string) });
                if (pm == null) return sb.Append("ERR Menu.Play not found\n").ToString();
                pm.Invoke(menu, new object[] { id });
                InvalidateRound();
                sb.Append("played ").Append(id).Append('\n');
            }
            catch (Exception e)
            {
                var inner = e.InnerException ?? e;
                sb.Append("EX ").Append(inner.GetType().Name).Append(": ").Append(inner.Message).Append('\n');
            }
            return sb.ToString();
        }

        // Scene readiness is polled by the MCP client, never by blocking the game thread.

        static string ReturnToMenu()
        {
            var r = Root;
            if (r == null) return "ERR no tree\n";
            var player = FindAnywhere("Player");
            if (player == null) return "ERR no Player\n";
            var m = player.GetType().GetMethod("ExitToMenu", Type.EmptyTypes);
            if (m == null) return "ERR ExitToMenu not found\n";
            m.Invoke(player, null);
            InvalidateRound();
            return "ok\n";
        }

        // ---- 棋盘操作 ----

        /// 直接调用 Solver.Click 推进状态，再把结果写回 Grid.State 并请求重绘。
        ///
        /// 坐标约定（对外统一）：x = 列，y = 行，(0,0) 是左上角。
        /// 但游戏的 Solver.Click(state, x, y, ...) 里 state[x, y] 是【行,列】，
        /// 即它的第一个下标是行。所以调用游戏前必须把 x/y 换过来，
        /// 否则点到的格子会沿对角线镜像（这正是之前 [W] 排查出的 bug）。
        static string Click(string[] p)
        {
            if (p.Length < 3) return "ERR usage: click x y [flag|question]\n";
            int col = int.Parse(p[1]);
            int row = int.Parse(p[2]);
            string mode = p.Length > 3 ? p[3] : "reveal";

            var grid = GetGrid();
            if (grid == null) return "ERR no grid\n";
            var ty = grid.GetType();
            var solver = ty.GetProperty("Solver")?.GetValue(grid);
            if (solver == null) return "ERR no solver\n";
            var stateObj = ty.GetProperty("State")?.GetValue(grid);
            if (stateObj == null) return "ERR no state\n";

            var sb = new StringBuilder();
            try
            {
                var flag = (mode == "flag" || mode == "question");
                // 两代签名不同：
                //   1 代 Click(char[,] state, int x, int y, bool setFlag, bool revealQuestion)
                //   2 代 Click(string[,] state, string[,] problem, int x, int y, bool flag, bool question)
                var clickM = PickSolverMethod(solver, "Click", grid);
                if (clickM == null) return "ERR no Click\n";
                var ps = clickM.GetParameters();

                // 两代参数顺序不同：
                //   1 代 Click(char[,] state, int x, int y, bool setFlag, bool revealQuestion)
                //   2 代 Click(string[,] rawProblem, string[,] state, int x, int y, ...)
                // 所以按【参数名】而不是位置来填，避免把 rawProblem 和 state 传反。
                var problemObj = ty.GetProperty("Problem")?.GetValue(grid);
                var args = new object[ps.Length];
                int intSeen = 0;
                for (int i = 0; i < ps.Length; i++)
                {
                    var pt = ps[i].ParameterType;
                    var nm = (ps[i].Name ?? "").ToLowerInvariant();

                    // 游戏要的是 (行, 列)，我们拿到的是 (列, 行)
                    if (pt == typeof(int)) { args[i] = (intSeen == 0) ? row : col; intSeen++; }
                    else if (pt == typeof(bool)) args[i] = flag;
                    else if (nm.Contains("problem") || nm.Contains("raw")) args[i] = problemObj;
                    else if (nm.Contains("state")) args[i] = stateObj;
                    else if (pt.IsArray)
                    {
                        // 名字不可靠时按类型猜：能接受 stateObj 的给 state，否则给 problem
                        args[i] = pt.IsInstanceOfType(stateObj) ? stateObj : problemObj;
                    }
                    else args[i] = ps[i].HasDefaultValue ? ps[i].DefaultValue : null;
                }
                clickM.Invoke(solver, args);
                sb.Append("clicked col=").Append(col).Append(" row=").Append(row).Append(" mode=").Append(mode).Append('\n');

                // 让画面刷新
                try
                {
                    var pl = GetPlayer();
                    var um = pl?.GetType().GetMethod("UpdatePuzzleGrid", Type.EmptyTypes);
                    if (um != null) um.Invoke(pl, null);
                }
                catch { }
            }
            catch (Exception e)
            {
                var inner = e.InnerException ?? e;
                var msg = inner.Message ?? "";
                sb.Append("EX ").Append(inner.GetType().Name).Append(": ").Append(msg).Append('\n');

                // 复现游戏 Player._GuiInput 的行为：
                // 插错旗 / 踩雷都会 SetImperfect(true)（记为非完美通关），
                // 并在该格打上 "!{wrong}" 标记。之前桥接只 catch 成文本，
                // 把这层判定整个绕过了。
                if (msg.IndexOf("non-bomb", StringComparison.OrdinalIgnoreCase) >= 0
                    || msg.IndexOf("bomb", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    try
                    {
                        var hintCells = ty.GetProperty("HintCells")?.GetValue(grid)
                                        as System.Collections.IList;
                        hintCells?.Add(new ValueTuple<int, int, string>(row, col, "!{wrong}"));
                    }
                    catch { }
                    try
                    {
                        var pl = GetPlayer();
                        var setImp = pl?.GetType().GetMethod("SetImperfect",
                            BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                        if (setImp != null) setImp.Invoke(pl, new object[] { true });
                    }
                    catch { }
                    sb.Append("imperfect=true (游戏会把这局记为非完美通关)\n");
                }
            }
            return sb.ToString() + DumpView();
        }

        /// 选出与当前 State 类型匹配的重载。
        /// 2 代的 Click(rawProblem, state, ...) 里 state 不在第一个参数，
        /// 所以只要「任意一个参数类型能接受 stateObj」就算匹配。
        static MethodInfo PickSolverMethod(object solver, string name, object grid)
        {
            var stateObj = grid.GetType().GetProperty("State")?.GetValue(grid);
            var all = new List<MethodInfo>();
            foreach (var m in solver.GetType().GetMethods())
                if (m.Name == name) all.Add(m);
            if (all.Count == 0) return null;

            // 1) 首参能接受 stateObj
            if (stateObj != null)
            {
                foreach (var m in all)
                {
                    var ps = m.GetParameters();
                    if (ps.Length > 0 && ps[0].ParameterType.IsInstanceOfType(stateObj)) return m;
                }
                // 2) 任意参数能接受 stateObj（2 代 Click(rawProblem, state, ...)）
                foreach (var m in all)
                    foreach (var pp in m.GetParameters())
                        if (pp.ParameterType.IsInstanceOfType(stateObj)) return m;
            }
            // 3) 无参重载（1 代 GetInitialState()）
            foreach (var m in all)
                if (m.GetParameters().Length == 0) return m;
            return all[0];
        }

        static string ClickSafe(string[] p)
        {
            try { return Click(p); }
            catch (Exception e)
            {
                var sb = new StringBuilder();
                var cur = e;
                int depth = 0;
                while (cur != null && depth < 5)
                {
                    sb.Append("[").Append(depth).Append("] ").Append(cur.GetType().FullName).Append(": ").Append(cur.Message).Append('\n');
                    if (cur.StackTrace != null)
                        sb.Append(cur.StackTrace).Append('\n');
                    cur = cur.InnerException;
                    depth++;
                }
                return sb.ToString();
            }
        }

        /// Use the game's Restart to preserve its save-state and FragileStar semantics.
        static string ResetBoard()
        {
            var grid = GetGridReady();
            if (grid == null) return "ERR no grid/solver\n";
            var player = GetPlayer();
            if (player == null) return "ERR no player\n";
            try
            {
                // The game's message-box button hides the overlay before invoking its
                // callback. Reset can also be called after a win, so reproduce that order
                // before Restart to avoid leaving the win/restart dialog over a fresh board.
                var overlay = FindAnywhere("MessageBoxOverlay") as CanvasItem;
                if (overlay != null && overlay.Visible) overlay.Visible = false;

                var restart = player.GetType().GetMethod("Restart",
                    BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic,
                    null, Type.EmptyTypes, null);
                if (restart == null) return "ERR no Player.Restart; state was not changed\n";
                restart.Invoke(player, null);
                InvalidateRound();
                return "reset\n" + DumpView();
            }
            catch (Exception e)
            {
                var inner = e.InnerException ?? e;
                return "EX " + inner.GetType().Name + ": " + inner.Message + "\n";
            }
        }

        /// 单步提示：只给「一步」。
        /// 实现：用 Solver.SolveIrrefutably 算出所有可推格，但只返回其中第一个。
        /// 这样效果等价于「按一次提示按钮只给一步」，比 hint 温和。
        static string GetHintOneStep()
        {
            var full = GetHint();
            if (full.StartsWith("ERR") || full.Contains("EX ")) return full;

            string firstSafe = null, firstMine = null;
            foreach (var ln in full.Split('\n'))
            {
                if (ln.StartsWith("safe=") && firstSafe == null)
                {
                    var parts = ln.Substring(5).Trim().Split(' ');
                    if (parts.Length > 0 && parts[0].Length > 0) firstSafe = parts[0];
                }
                else if (ln.StartsWith("mines=") && firstMine == null)
                {
                    var parts = ln.Substring(6).Trim().Split(' ');
                    if (parts.Length > 0 && parts[0].Length > 0) firstMine = parts[0];
                }
            }

            var sb = new StringBuilder();
            if (firstSafe == null && firstMine == null)
            {
                sb.Append("no-step\n");
                return sb.ToString();
            }
            // 优先给"可翻"的格子（推进局面），没有才给雷
            if (firstSafe != null) sb.Append("safe=").Append(firstSafe).Append('\n');
            else if (firstMine != null) sb.Append("mines=").Append(firstMine).Append('\n');
            sb.Append("note=只给一步；完整可推集合请用 get_hint\n");
            return sb.ToString();
        }

        /// 让游戏自己的求解器算出一批「必定可确定」的格子。
        /// 做法：复制当前 State 交给 SolveIrrefutably，对比前后差异：
        ///   - 由 '#' 变成线索/数字 → 该格必定不是雷，可翻
        ///   - 由 '#' 变成 F          → 该格必定是雷，可插旗
        static string GetHint()
        {
            var grid = GetGridReady();
            if (grid == null) return "ERR no grid\n";
            var ty = grid.GetType();
            var solver = ty.GetProperty("Solver")?.GetValue(grid);
            if (solver == null) return "ERR no solver\n";
            var stateObj = ty.GetProperty("State")?.GetValue(grid);
            if (stateObj == null) return "ERR no state\n";

            var sb = new StringBuilder();
            try
            {
                // 克隆一份（类型随版本不同）
                object copy;
                if (stateObj is char[,] ca) copy = (char[,])ca.Clone();
                else if (stateObj is string[,] sa) copy = (string[,])sa.Clone();
                else return "ERR unsupported state type " + stateObj.GetType().Name + "\n";

                // 找接受该类型的 SolveIrrefutably 重载
                MethodInfo target = null;
                foreach (var mm in solver.GetType().GetMethods())
                {
                    if (mm.Name != "SolveIrrefutably") continue;
                    var ps0 = mm.GetParameters();
                    if (ps0.Length > 0 && ps0[0].ParameterType.IsInstanceOfType(copy)) { target = mm; break; }
                }
                if (target == null) return "ERR no matching SolveIrrefutably\n";

                var problemObj = ty.GetProperty("Problem")?.GetValue(grid);
                if (problemObj == null) problemObj = solver.GetType().GetProperty("RawProblem")?.GetValue(solver);

                // 两代参数顺序不同，按名字填：
                //   1 代 SolveIrrefutably(char[,] state, bool, bool)
                //   2 代 SolveIrrefutably(string[,] rawProblem, string[,] state, bool, bool)
                var pars = target.GetParameters();
                var args = new object[pars.Length];
                for (int i = 0; i < pars.Length; i++)
                {
                    var pt = pars[i].ParameterType;
                    var nm2 = (pars[i].Name ?? "").ToLowerInvariant();
                    if (nm2.Contains("problem") || nm2.Contains("raw")) args[i] = problemObj;
                    else if (nm2.Contains("state")) args[i] = copy;
                    else if (pt == typeof(bool))
                    {
                        // 关键：SolveIrrefutably(state, vanillaOnly=false, useMineCount=true)
                        // 第三个参数 useMineCount 默认是 true —— 启用「总雷数」约束。
                        // 早期版本这里一律传 false，把总雷数约束关掉了，
                        // 导致残局推不动（雷数明明够用却推不出）。
                        args[i] = nm2.Contains("minecount") || nm2.Contains("usemine") || nm2.Contains("usetotal");
                    }
                    else if (pt == typeof(int)) args[i] = -1;
                    else if (pars[i].HasDefaultValue) args[i] = pars[i].DefaultValue;
                    else args[i] = null;
                }
                var changed = target.Invoke(solver, args);
                sb.Append("deduced=").Append(changed).Append('\n');

                // 只有原本未翻开的格子才算“新推出来的”
                var reveal = new List<string>();
                var mines = new List<string>();
                int w = copy.GetType() == typeof(char[,]) ? ((char[,])copy).GetLength(0) : ((string[,])copy).GetLength(0);
                int h = copy.GetType() == typeof(char[,]) ? ((char[,])copy).GetLength(1) : ((string[,])copy).GetLength(1);

                // 注意：这里 x/y 是游戏原生下标（x=行, y=列），
                // 但对外约定是 (列, 行)，所以输出时要交换，写成 "列,行"。
                for (int y = 0; y < h; y++)
                {
                    for (int x = 0; x < w; x++)
                    {
                        string before = stateObj is char[,] cb ? cb[x, y].ToString() : ((string[,])stateObj)[x, y];
                        string after = copy is char[,] cc ? cc[x, y].ToString() : ((string[,])copy)[x, y];
                        if (before != "#") continue;
                        if (after == "#" || after == "?") continue;
                        string coord = y + "," + x;   // (列, 行)
                        if (after == "F" || after == "f") mines.Add(coord);
                        else reveal.Add(coord);
                    }
                }
                sb.Append("safe=").Append(string.Join(" ", reveal.ToArray())).Append('\n');
                sb.Append("mines=").Append(string.Join(" ", mines.ToArray())).Append('\n');

                // 同时给出猜测后的完整盘面，便于模型理解。
                // 注意变量语义：上面 w = GetLength(0) = 行数，h = GetLength(1) = 列数。
                // 早期这里把二者当「宽/高」用，非正方形盘面（如 [2#] 的 5x10）
                // 会打印成转置形状，看不出来但会误导。
                if (copy is char[,] cgrid) PrintArr(cgrid, sb);
                else
                {
                    var sgrid = (string[,])copy;
                    int rows = w, cols = h;      // 行 = GetLength(0)
                    for (int r = 0; r < rows; r++)
                    {
                        sb.Append("  ");
                        for (int c = 0; c < cols; c++) sb.Append(sgrid[r, c]);
                        sb.Append('\n');
                    }
                }
            }
            catch (Exception e)
            {
                var inner = e.InnerException ?? e;
                sb.Append("EX ").Append(inner.GetType().Name).Append(": ").Append(inner.Message).Append('\n');
            }
            return sb.ToString();
        }

        /// 游戏原生提示按钮用的 ExplainStep，看它给玩家什么
        static string NativeHint()
        {
            var grid = GetGrid();
            if (grid == null) return "ERR no grid\n";
            var ty = grid.GetType();
            var solver = ty.GetProperty("Solver")?.GetValue(grid);
            var state = ty.GetProperty("State")?.GetValue(grid) as char[,];
            if (solver == null || state == null) return "ERR no solver/state\n";
            var sb = new StringBuilder();
            try
            {
                var raw = solver.GetType().GetProperty("RawProblem")?.GetValue(solver) as char[,];
                var meta = solver.GetType().GetProperty("MetaInfo")?.GetValue(solver) as string;
                var analyzerType = FindType("MinesweeperAnalyzer");
                if (analyzerType == null) return "ERR no analyzer type\n";
                var analyzer = Activator.CreateInstance(analyzerType, new object[] { raw, meta ?? "" });

                var m = analyzerType.GetMethod("ExplainStep");
                var pars = m.GetParameters();
                var args = new object[pars.Length];
                args[0] = state;
                // 其余形参：按顺序尽量给安全值
                for (int i = 1; i < pars.Length; i++)
                {
                    if (pars[i].HasDefaultValue) args[i] = pars[i].DefaultValue;
                    else if (pars[i].ParameterType == typeof(bool)) args[i] = false;
                    else if (pars[i].ParameterType == typeof(int)) args[i] = -1;
                    else args[i] = null;
                }
                var enumerable = m.Invoke(analyzer, args) as System.Collections.IEnumerable;
                if (enumerable == null) return sb.Append("ExplainStep null\n").ToString();

                int n = 0;
                foreach (var step in enumerable)
                {
                    n++;
                    if (n > 8) { sb.Append("...\n"); break; }
                    var arr = step as string[];
                    if (arr == null) continue;
                    sb.Append("step").Append(n).Append(": ");
                    sb.Append(string.Join(" | ", arr)).Append('\n');
                }
                sb.Append("steps=").Append(n).Append('\n');
            }
            catch (Exception e)
            {
                var inner = e.InnerException ?? e;
                sb.Append("EX ").Append(inner.GetType().Name).Append(": ").Append(inner.Message).Append('\n');
            }
            return sb.ToString();
        }

        /// 列出 LevelManager.LevelSets 的真实键（Menu.Play 只认这些）
        static string ListSetKeys()
        {
            var sb = new StringBuilder();
            try
            {
                var lm = FindType("LevelManager");
                if (lm == null) return "ERR no LevelManager\n";
                var prop = lm.GetProperty("LevelSets",
                    BindingFlags.Public | BindingFlags.Static | BindingFlags.NonPublic);
                if (prop == null) return "ERR no LevelSets\n";
                var dict = prop.GetValue(null, null) as System.Collections.IDictionary;
                if (dict == null) return "ERR LevelSets null\n";

                // 快照键：游戏会在后台持续往 LevelSets 里加东西（2 代尤其明显），
                // 直接枚举会抛 "Collection was modified"。
                var keys = new List<object>();
                try
                {
                    var arr = new object[dict.Count];
                    dict.Keys.CopyTo(arr, 0);
                    keys.AddRange(arr);
                }
                catch
                {
                    foreach (System.Collections.DictionaryEntry e in dict) keys.Add(e.Key);
                }

                int emitted = 0;
                sb.Append("count=").Append(keys.Count).Append('\n');
                foreach (var keyObj in keys)
                {
                    var name = keyObj as string ?? "?";
                    object item = null;
                    try { item = dict[keyObj]; } catch { continue; }
                    if (item == null) continue;
                    var t = item.GetType();
                    var setN = t.GetProperty("SetName")?.GetValue(item) as string;
                    var puzzles = t.GetProperty("Puzzles")?.GetValue(item) as System.Collections.ICollection;
                    var fc = t.GetProperty("FinishedCount")?.GetValue(item);
                    sb.Append(name);
                    if (setN != null && setN != name) sb.Append(" (SetName=").Append(setN).Append(')');
                    if (puzzles != null) sb.Append("  puzzles=").Append(puzzles.Count);
                    if (fc != null) sb.Append("  finished=").Append(fc);
                    sb.Append('\n');
                    if (++emitted >= 400) { sb.Append("...\n"); break; }
                }
            }
            catch (Exception e) { sb.Append("EX ").Append(e.Message).Append('\n'); }
            return sb.ToString();
        }

        /// 判断是 1 代还是 2 代。
        /// 依据：State 数组元素类型（1 代 char，2 代 string）——
        /// 这是两代最本质的差异，比程序集名/键名都可靠。
        static string GameVersion()
        {
            var sb = new StringBuilder();
            try
            {
                var grid = GetGrid();
                // 只有真在关卡里（State 是数组）才能靠类型判定。
                // 菜单场景下 PuzzleGrid 节点可能已存在但 State 还是 null。
                var st0 = grid?.GetType().GetProperty("State")?.GetValue(grid);
                if (st0 is char[,] || st0 is string[,])
                {
                    sb.Append("stateType=").Append(st0.GetType().FullName).Append('\n');
                    var gen = (st0 is string[,]) ? "2" : "1";
                    sb.Append("generation=").Append(gen).Append('\n');
                }
                else
                {
                    // 不在关卡里：退回看程序集
                    sb.Append("stateType=").Append(st0 == null ? "null" : st0.GetType().FullName).Append('\n');
                    foreach (var a in AppDomain.CurrentDomain.GetAssemblies())
                    {
                        var nm = a.GetName().Name ?? "";
                        if (nm.Contains("Minesweeper Variants"))
                        {
                            sb.Append("assembly=").Append(nm).Append('\n');
                            sb.Append("generation=").Append(nm.EndsWith(" 2") ? "2" : "1").Append('\n');
                            break;
                        }
                    }
                }
                // 顺带报告集合键样例，便于排查
                var lm = FindType("LevelManager");
                var dict = lm?.GetProperty("LevelSets",
                    BindingFlags.Public | BindingFlags.Static | BindingFlags.NonPublic)?.GetValue(null, null)
                    as System.Collections.IDictionary;
                if (dict != null) sb.Append("levelSetsCount=").Append(dict.Count).Append('\n');
            }
            catch (Exception e) { sb.Append("EX ").Append(e.Message).Append('\n'); }
            return sb.ToString();
        }

        /// 把 State 每格的原始字符串（带引号）打出来，用于确认两代的编码差异
        static string RawCells()
        {
            var grid = GetGrid();
            if (grid == null) return "ERR no grid\n";
            int w, h;
            var cells = ReadStateAsStrings(grid, out w, out h);
            if (cells == null) return "ERR no state\n";
            var sb = new StringBuilder();
            sb.Append("size=").Append(w).Append('x').Append(h).Append('\n');
            for (int y = 0; y < h; y++)
            {
                for (int x = 0; x < w; x++)
                    sb.Append('[').Append(cells[x, y]).Append(']');
                sb.Append('\n');
            }
            return sb.ToString();
        }

        /// 诊断 Click 的参数填充
        static string ClickDebug(string[] p)
        {
            var grid = GetGrid();
            if (grid == null) return "ERR no grid\n";
            var ty = grid.GetType();
            var solver = ty.GetProperty("Solver")?.GetValue(grid);
            if (solver == null) return "ERR no solver\n";
            var stateObj = ty.GetProperty("State")?.GetValue(grid);
            var problemObj = ty.GetProperty("Problem")?.GetValue(grid);

            var sb = new StringBuilder();
            sb.Append("stateType=").Append(stateObj?.GetType().FullName ?? "null").Append('\n');
            sb.Append("problemType=").Append(problemObj?.GetType().FullName ?? "null").Append('\n');

            var m = PickSolverMethod(solver, "Click", grid);
            if (m == null) return sb.Append("no Click\n").ToString();
            sb.Append("chosen=").Append(m).Append('\n');
            foreach (var pp in m.GetParameters())
                sb.Append("   ").Append(pp.ParameterType.Name).Append(' ').Append(pp.Name).Append('\n');

            if (p.Length >= 3)
            {
                // 同样：对外 x=列 y=行，游戏要 (行, 列)
                int col = int.Parse(p[1]), row = int.Parse(p[2]);
                var ps = m.GetParameters();
                var args = new object[ps.Length];
                int intSeen = 0;
                for (int i = 0; i < ps.Length; i++)
                {
                    var pt = ps[i].ParameterType;
                    if (i == 0) args[i] = stateObj;
                    else if (pt == typeof(int)) { args[i] = (intSeen == 0) ? row : col; intSeen++; }
                    else if (pt == typeof(bool)) args[i] = false;
                    else if (pt.IsArray) args[i] = problemObj;
                    else args[i] = null;
                    sb.Append("  arg").Append(i).Append(" = ").Append(args[i] ?? "null").Append('\n');
                }
                try { m.Invoke(solver, args); sb.Append("invoke ok\n"); }
                catch (Exception e)
                {
                    var inner = e.InnerException ?? e;
                    sb.Append("EX ").Append(inner.GetType().Name).Append(": ").Append(inner.Message).Append('\n');
                    sb.Append(inner.StackTrace).Append('\n');
                }
            }
            return sb.ToString();
        }

        /// 检查是否已解开，若已解开就触发游戏自己的结算（记录存档、播胜利音效）。
        /// 游戏只在 _GuiInput / _Input 里调用 Win()，而我们直接调 Solver.Click
        /// 绕过了那段，所以必须显式补一次，否则通关不会被记录。
        /// 触发游戏内建的「自动翻开剩余格」。
        ///
        /// 这不是作弊：游戏本身就支持。条件由 Solver.CanAutoFinish 判定 ——
        /// 已插旗数 == 总雷数，或者「剩余雷数 == 未翻开格数」。
        /// 满足后游戏会把所有剩余格直接翻开并结算（Player.TryAutoFinish）。
        static string AutoFinishLevel()
        {
            var sb = new StringBuilder();
            try
            {
                var grid = GetGridReady();
                if (grid == null) return "ERR no grid\n";
                var player = GetPlayer();
                if (player == null) return "ERR no player\n";
                var ty = grid.GetType();
                var solver = ty.GetProperty("Solver")?.GetValue(grid);
                if (solver == null) return "ERR no solver\n";
                var state = ty.GetProperty("State")?.GetValue(grid);
                if (state == null) return "ERR no state\n";

                ObserveRound(grid);
                if (IsBoardFinished(grid))
                    return "CanAutoFinish=True\n" + FinishLevel();

                // 先问游戏能不能自动完成
                var can = solver.GetType().GetMethod("CanAutoFinish");
                if (can == null) return "ERR no CanAutoFinish\n";
                var canArgs = BuildStateArgs(can, state);
                var okVal = (bool)can.Invoke(solver, canArgs);
                sb.Append("CanAutoFinish=").Append(okVal).Append('\n');
                if (!okVal)
                {
                    sb.Append("note=条件不满足（需「已插旗数==总雷数」或「剩余雷数==未翻开格数」）\n");
                    return sb.ToString();
                }

                // 走游戏的 TryAutoFinish（私有方法，反射调用）
                var tf = player.GetType().GetMethod("TryAutoFinish",
                    BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                if (tf == null) return sb.Append("ERR no TryAutoFinish\n").ToString();
                tf.Invoke(player, null);
                ObserveRound(grid);
                // Native TryAutoFinish calls Win itself; do not settle a second time.
                if (IsBoardFinished(grid)) _roundSettled = true;
                sb.Append("TryAutoFinish invoked\n");
            }
            catch (Exception e)
            {
                var inner = e.InnerException ?? e;
                sb.Append("EX ").Append(inner.GetType().Name).Append(": ")
                  .Append(inner.Message).Append('\n');
            }
            return sb.ToString();
        }

        /// 按方法形参拼 state 参数（两代签名不同）
        static object[] BuildStateArgs(MethodInfo m, object state)
        {
            var ps = m.GetParameters();
            var args = new object[ps.Length];
            for (int i = 0; i < ps.Length; i++)
            {
                if (ps[i].ParameterType.IsInstanceOfType(state)) args[i] = state;
                else if (ps[i].ParameterType == typeof(bool)) args[i] = true;
                else args[i] = ps[i].HasDefaultValue ? ps[i].DefaultValue : null;
            }
            return args;
        }

        /// 报告当前关卡在存档里的「完美通关」记录。
        ///
        /// 依据 LevelManager.IsLevelPerfect(puzzle)：
        /// 游戏在 Win() 里调 RecordFinishLevel(puzzle, 0, !Imperfect, ...)，
        /// 所以只要这局全程没踩雷、没插错旗，就会被记为完美。
        static string DumpPerfect(string arg)
        {
            var sb = new StringBuilder();
            try
            {
                // 支持 "perfect <关卡ID>" 查任意关卡；不传则查当前关卡
                string puzzle = null;
                if (arg != null && arg.IndexOf("-", StringComparison.Ordinal) > 0)
                    puzzle = arg;
                if (puzzle == null)
                {
                    var grid = GetGrid();
                    if (grid == null) return "ERR no grid\n";
                    puzzle = grid.GetType().GetProperty("FileName")?.GetValue(grid) as string;
                }
                if (string.IsNullOrEmpty(puzzle)) return "ERR no puzzle id\n";
                sb.Append("puzzle=").Append(puzzle).Append('\n');

                var lm = FindType("LevelManager");
                if (lm == null) return sb.Append("ERR no LevelManager\n").ToString();

                var m = lm.GetMethod("IsLevelPerfect",
                    BindingFlags.Public | BindingFlags.Static | BindingFlags.NonPublic);
                if (m != null)
                {
                    var v = m.Invoke(null, new object[] { puzzle });
                    sb.Append("IsLevelPerfect=").Append(v is bool b && b ? "True" : "False").Append('\n');
                }
                var mu = lm.GetMethod("IsLevelUltimatePerfect",
                    BindingFlags.Public | BindingFlags.Static | BindingFlags.NonPublic);
                if (mu != null)
                {
                    var v = mu.Invoke(null, new object[] { puzzle });
                    sb.Append("IsLevelUltimatePerfect=").Append(v is bool b2 && b2 ? "True" : "False").Append('\n');
                }

                // 直接读出原始位掩码并解码。
                // RecordFinishLevel 存的不是时间，是位掩码：
                //   bit0    = 完美通关（IsLevelPerfect）
                //   bit2    = 通关过（IsLevelFinished）
                //   bit3-5  = 重玩计数（每次重玩 +8，溢出到 bit3 以上）
                //   bit6    = 极限完美（isUltimate）
                var dict = GetPuzzleDict();
                if (dict != null && dict.Contains(puzzle))
                {
                    var raw = dict[puzzle];
                    if (raw is int bits)
                    {
                        sb.Append("rawBits=").Append(bits).Append('\n');
                        sb.Append("  binary=").Append(Convert.ToString(bits, 2).PadLeft(8, '0')).Append('\n');
                        sb.Append("  perfect(bit0)=").Append((bits & 1) != 0).Append('\n');
                        sb.Append("  finished(bit2)=").Append((bits & 4) != 0).Append('\n');
                        sb.Append("  replayCount(bits3-5)=").Append((bits >> 3) & 7).Append('\n');
                        sb.Append("  ultimate(bit6)=").Append((bits & 0x40) != 0).Append('\n');
                    }
                }
                else
                {
                    sb.Append("rawBits=0 (未记录)\n");
                }
            }
            catch (Exception e) { sb.Append("EX ").Append(e.Message).Append('\n'); }
            return sb.ToString();
        }

        /// 取出 SaveData.Data.Puzzles 字典（关卡ID -> 位掩码）。
        static System.Collections.IDictionary GetPuzzleDict()
        {
            try
            {
                var t = FindType("SaveData");
                if (t == null) return null;
                object data = null;
                var dp = t.GetProperty("Data", BindingFlags.Public | BindingFlags.Static);
                if (dp != null) data = dp.GetValue(null, null);
                if (data == null)
                {
                    var df = t.GetField("Data", BindingFlags.Public | BindingFlags.Static);
                    if (df != null) data = df.GetValue(null);
                }
                if (data == null) return null;
                var pp = data.GetType().GetProperty("Puzzles");
                if (pp != null) return pp.GetValue(data) as System.Collections.IDictionary;
                var pf = data.GetType().GetField("Puzzles");
                if (pf != null) return pf.GetValue(data) as System.Collections.IDictionary;
                return null;
            }
            catch { return null; }
        }

        /// 报告当前这局是否已被游戏记为「非完美通关」。
        ///
        /// 判定来源：SaveState.Data.Board.Imperfect。
        /// 游戏在两种情况下会把它置为 true（Player._GuiInput 的 catch 分支）：
        ///   1) 插旗插在非雷格  -> 异常 "You flagged a non-bomb!"
        ///   2) 翻开到雷        -> 异常 "You clicked a bomb!"
        /// 一旦置位，即使最后打完也拿不到完美星。
        static string DumpImperfect()
        {
            var sb = new StringBuilder();
            try
            {
                var t = FindType("SaveState");
                if (t == null) return "ERR no SaveState\n";
                object data = null;
                var dp = t.GetProperty("Data", BindingFlags.Public | BindingFlags.Static);
                if (dp != null) data = dp.GetValue(null, null);
                if (data == null)
                {
                    var df = t.GetField("Data", BindingFlags.Public | BindingFlags.Static);
                    if (df != null) data = df.GetValue(null);
                }
                if (data == null) return "ERR no SaveState.Data\n";

                object board = null;
                var bp = data.GetType().GetProperty("Board");
                if (bp != null) board = bp.GetValue(data);
                if (board == null)
                {
                    var bf = data.GetType().GetField("Board");
                    if (bf != null) board = bf.GetValue(data);
                }
                if (board == null) return "ERR no SaveState.Data.Board\n";

                object imp = null;
                var ip = board.GetType().GetProperty("Imperfect");
                if (ip != null) imp = ip.GetValue(board);
                if (imp == null)
                {
                    var iff = board.GetType().GetField("Imperfect");
                    if (iff != null) imp = iff.GetValue(board);
                }
                sb.Append("Imperfect=").Append(imp is bool b ? (b ? "True" : "False") : "?").Append('\n');

                var pu = board.GetType().GetProperty("Puzzle");
                if (pu != null) sb.Append("puzzle=").Append(pu.GetValue(board)).Append('\n');
            }
            catch (Exception e) { sb.Append("EX ").Append(e.Message).Append('\n'); }
            return sb.ToString();
        }

        /// 打印与「不许靠猜」相关的设置，便于确认当前规则。
        static string DumpOptions()
        {
            var sb = new StringBuilder();
            try
            {
                var t = FindType("SaveData");
                if (t == null) return "ERR no SaveData type\n";
                object data = null;
                var dp = t.GetProperty("Data", BindingFlags.Public | BindingFlags.Static);
                if (dp != null) data = dp.GetValue(null, null);
                if (data == null)
                {
                    var df = t.GetField("Data", BindingFlags.Public | BindingFlags.Static);
                    if (df != null) data = df.GetValue(null);
                }
                if (data == null) return "ERR no SaveData.Data\n";
                object opt = null;
                var op = data.GetType().GetProperty("Options",
                    BindingFlags.Public | BindingFlags.Instance);
                if (op != null) opt = op.GetValue(data);
                if (opt == null)
                {
                    var of = data.GetType().GetField("Options",
                        BindingFlags.Public | BindingFlags.Instance);
                    if (of != null) opt = of.GetValue(data);
                }
                if (opt == null) return "ERR no Options (SaveData=" + data.GetType().FullName + ")\n";
                foreach (var f in opt.GetType().GetFields(
                    BindingFlags.Instance | BindingFlags.Public))
                {
                    var n = f.Name;
                    if (n.IndexOf("Guess", StringComparison.OrdinalIgnoreCase) < 0
                        && n.IndexOf("Hint", StringComparison.OrdinalIgnoreCase) < 0
                        && n.IndexOf("AutoComplete", StringComparison.OrdinalIgnoreCase) < 0)
                        continue;
                    sb.Append(n).Append('=').Append(f.GetValue(opt)).Append('\n');
                }
            }
            catch (Exception e) { sb.Append("EX ").Append(e.Message).Append('\n'); }
            return sb.ToString();
        }

        static void InvalidateRound()
        {
            _roundGrid = null;
            _roundState = null;
            _roundPuzzle = null;
            _roundId = null;
            _roundSettled = false;
        }

        static void ObserveRound(object grid)
        {
            var type = grid.GetType();
            var state = type.GetProperty("State")?.GetValue(grid);
            var puzzle = type.GetProperty("FileName")?.GetValue(grid) as string;
            if (!ReferenceEquals(grid, _roundGrid) || !ReferenceEquals(state, _roundState)
                || puzzle != _roundPuzzle)
            {
                _roundGrid = grid;
                _roundState = state;
                _roundPuzzle = puzzle;
                _roundId = _sessionId + "-" + (++_roundSeq);
                _roundSettled = false;
            }
        }

        static bool IsBoardFinished(object grid)
        {
            var type = grid.GetType();
            var solver = type.GetProperty("Solver")?.GetValue(grid);
            var state = type.GetProperty("State")?.GetValue(grid);
            if (solver == null || state == null) throw new InvalidOperationException("no solver/state");
            foreach (var method in solver.GetType().GetMethods())
            {
                if (method.Name != "IsFinished") continue;
                var ps = method.GetParameters();
                if (ps.Length == 1 && ps[0].ParameterType.IsInstanceOfType(state))
                    return (bool)method.Invoke(solver, new[] { state });
            }
            throw new MissingMethodException("no matching IsFinished");
        }

        static string FinishLevel()
        {
            var sb = new StringBuilder();
            try
            {
                var grid = GetGridReady();
                var player = GetPlayer();
                if (grid == null) return "ERR no grid\n";
                if (player == null) return "ERR no player\n";
                ObserveRound(grid);
                bool done = IsBoardFinished(grid);
                sb.Append("IsFinished=").Append(done).Append('\n');
                if (!done) return sb.ToString();
                if (_roundSettled) return sb.Append("already-settled\n").ToString();

                var win = player.GetType().GetMethod("Win", Type.EmptyTypes);
                if (win == null) return sb.Append("ERR no Win\n").ToString();
                win.Invoke(player, null);
                _roundSettled = true;
                sb.Append("Win() invoked -> 结算已记录\n");
            }
            catch (Exception e)
            {
                var inner = e.InnerException ?? e;
                sb.Append("EX ").Append(inner.GetType().Name).Append(": ").Append(inner.Message).Append('\n');
            }
            return sb.ToString();
        }

        /// 走游戏原生入口 Menu.Play(setKey) 开局。
        /// 比 ForceSet 稳：由游戏自己处理 SaveState、结算与场景切换。
        static string PlayViaMenu(string setName)
        {
            var sb = new StringBuilder();
            try
            {
                var menu = FindAnywhere("Menu");
                if (menu == null)
                {
                    // 当前不在菜单：先回菜单
                    var tree0 = Engine.GetMainLoop() as SceneTree;
                    if (tree0 != null)
                    {
                        tree0.ChangeScene("res://Menu.tscn");
                        InvalidateRound();
                        sb.Append("回到菜单…\n");
                    }
                    return sb.Append("ERR 请先回到菜单再调用\n").ToString();
                }
                var pm = menu.GetType().GetMethod("Play", new[] { typeof(string) });
                if (pm == null) return "ERR no Menu.Play\n";
                pm.Invoke(menu, new object[] { setName });
                InvalidateRound();
                sb.Append("Menu.Play(").Append(setName).Append(") 已调用\n");
            }
            catch (Exception e)
            {
                var inner = e.InnerException ?? e;
                sb.Append("EX ").Append(inner.GetType().Name).Append(": ").Append(inner.Message).Append('\n');
            }
            return sb.ToString();
        }

        /// 直接从指定关卡集里取一关开局（绕过 Menu.Play 的解锁/进度逻辑）。
        /// 用于进入「还没开始玩」的关卡集，例如 [Q]7x7。
        /// 读出存档里「已通关」的关卡 ID 集合。拿不到就返回 null。
        static HashSet<string> GetFinishedPuzzleIds()
        {
            try
            {
                var t = FindType("SaveData");
                if (t == null) return null;
                object data = null;
                var dp = t.GetProperty("Data", BindingFlags.Public | BindingFlags.Static);
                if (dp != null) data = dp.GetValue(null, null);
                if (data == null)
                {
                    var df = t.GetField("Data", BindingFlags.Public | BindingFlags.Static);
                    if (df != null) data = df.GetValue(null);
                }
                if (data == null) return null;

                // SaveStruct.Puzzles 是 Dictionary<string,int>：
                //   key = 关卡 ID，value = 完成次数（>0 表示通关过）
                object puzzles = null;
                var pp = data.GetType().GetProperty("Puzzles");
                if (pp != null) puzzles = pp.GetValue(data);
                if (puzzles == null)
                {
                    var pf = data.GetType().GetField("Puzzles");
                    if (pf != null) puzzles = pf.GetValue(data);
                }
                var dict = puzzles as System.Collections.IDictionary;
                if (dict == null) return null;

                var set = new HashSet<string>();
                var keys = new object[dict.Count];
                dict.Keys.CopyTo(keys, 0);
                foreach (var k in keys)
                {
                    object v = null;
                    try { v = dict[k]; } catch { continue; }
                    if (v is int n && n > 0) set.Add(k as string ?? "");
                }
                return set;
            }
            catch { return null; }
        }

        static string ForceSet(string setName, int index = -1)
        {
            var sb = new StringBuilder();
            try
            {
                var lm = FindType("LevelManager");
                var prop = lm?.GetProperty("LevelSets",
                    BindingFlags.Public | BindingFlags.Static | BindingFlags.NonPublic);
                var dict = prop?.GetValue(null, null) as System.Collections.IDictionary;
                if (dict == null) return "ERR no LevelSets\n";

                // 先快照，避免枚举时被游戏修改（2 代后台会持续加集合）
                var entries = new List<KeyValuePair<string, object>>();
                try
                {
                    var ks = new object[dict.Count];
                    dict.Keys.CopyTo(ks, 0);
                    foreach (var k in ks)
                    {
                        object vv = null;
                        try { vv = dict[k]; } catch { }
                        if (vv != null) entries.Add(new KeyValuePair<string, object>(k as string ?? "", vv));
                    }
                }
                catch
                {
                    foreach (System.Collections.DictionaryEntry e in dict)
                        entries.Add(new KeyValuePair<string, object>(e.Key as string ?? "", e.Value));
                }

                // 先精确匹配键；否则按 SetName + 尺寸组合匹配
                object target = null;
                string foundKey = null;
                foreach (var kv in entries)
                {
                    if (kv.Key == setName) { target = kv.Value; foundKey = kv.Key; break; }
                }
                if (target == null)
                {
                    // 允许 "[Q]7x7" 这种：找 puzzles 里 id 前缀匹配的集合
                    foreach (var kv in entries)
                    {
                        var v = kv.Value;
                        var list = v?.GetType().GetProperty("Puzzles")?.GetValue(v) as System.Collections.IList;
                        if (list == null || list.Count == 0) continue;
                        var first = list[0]?.GetType().GetProperty("Name")?.GetValue(list[0]) as string;
                        if (first != null && first.StartsWith(setName + "-"))
                        {
                            target = v; foundKey = kv.Key; break;
                        }
                    }
                }
                // 前缀匹配之前，先精确找「键名完全等于 setName」的集合。
                // 否则传 "[M]5x5" 会被 StartsWith 抢先匹配到 "[M][@c]5x5"，
                // 导致打的关卡和预期不符（实测踩过）。
                if (target == null)
                {
                    foreach (var kv in entries)
                    {
                        if (kv.Key != setName) continue;
                        var v = kv.Value;
                        var list = v?.GetType().GetProperty("Puzzles")?.GetValue(v) as System.Collections.IList;
                        if (list == null || list.Count == 0) continue;
                        target = v; foundKey = kv.Key; break;
                    }
                }
                if (target == null)
                {
                    // 2 代键名带尺寸（"[V]5x5"）。传 "[V]" 时取该前缀下第一个集合。
                    // 注意：StartsWith 会命中 "[M][@c]" 这类带后缀的键，
                    // 所以先按「最长公共前缀长度」排序，优先选最贴近的。
                    var bestKey = (string)null;
                    object bestVal = null;
                    foreach (var kv in entries)
                    {
                        var k = kv.Key;
                        if (k != setName && !k.StartsWith(setName)) continue;
                        var v = kv.Value;
                        var list = v?.GetType().GetProperty("Puzzles")?.GetValue(v) as System.Collections.IList;
                        if (list == null || list.Count == 0) continue;
                        if (bestKey == null || k.Length < bestKey.Length)
                        {
                            bestKey = k;
                            bestVal = v;
                        }
                    }
                    if (bestVal != null) { target = bestVal; foundKey = bestKey; }
                }
                if (target == null)
                {
                    sb.Append("ERR set not found: ").Append(setName).Append("\n候选: ");
                    int c = 0;
                    foreach (System.Collections.DictionaryEntry e in dict)
                    {
                        var k = e.Key as string ?? "";
                        if (k.StartsWith("[Q]")) { sb.Append(k).Append(' '); if (++c > 12) break; }
                    }
                    sb.Append('\n');
                    return sb.ToString();
                }
                sb.Append("key=").Append(foundKey).Append('\n');

                var t = target.GetType();
                var plist = t.GetProperty("Puzzles")?.GetValue(target) as System.Collections.IList;
                if (plist == null || plist.Count == 0) return sb.Append("ERR no puzzles\n").ToString();

                string puzzleId = null;
                string firstId = null;
                if (index >= 0)
                {
                    // 指定了序号：直接取第 index 关（用于测试换盘面）
                    if (index >= plist.Count)
                        return sb.Append("ERR index out of range, count=")
                                 .Append(plist.Count).Append('\n').ToString();
                    puzzleId = plist[index]?.GetType().GetProperty("Name")?.GetValue(plist[index]) as string;
                    sb.Append("mode=index\n");
                }
                else
                {
                    // 优先选「还没通关过」的关卡；都打过了就退回第一关。
                    var finishedIds = GetFinishedPuzzleIds();
                    for (int i = 0; i < plist.Count; i++)
                    {
                        var nm = plist[i]?.GetType().GetProperty("Name")?.GetValue(plist[i]) as string;
                        if (string.IsNullOrEmpty(nm)) continue;
                        if (firstId == null) firstId = nm;
                        if (finishedIds == null || !finishedIds.Contains(nm))
                        {
                            puzzleId = nm;
                            break;
                        }
                    }
                    if (puzzleId == null) puzzleId = firstId;
                }
                if (puzzleId == null) return sb.Append("ERR no puzzle id\n").ToString();
                sb.Append("picked=").Append(puzzleId).Append('\n');

                var saveState = FindType("SaveState");
                if (saveState != null)
                {
                    var data = saveState.GetField("Data",
                        BindingFlags.Public | BindingFlags.Static | BindingFlags.NonPublic)?.GetValue(null);
                    if (data != null)
                    {
                        var dt = data.GetType();
                        dt.GetField("SetIdentifier")?.SetValue(data, foundKey);
                        var boardProp = dt.GetProperty("Board");
                        if (boardProp != null)
                        {
                            var bs = boardProp.PropertyType;
                            var inst = Activator.CreateInstance(bs);
                            bs.GetField("Puzzle")?.SetValue(inst, puzzleId);
                            boardProp.SetValue(data, inst);
                        }
                    }
                }

                var tree = Engine.GetMainLoop() as SceneTree;
                if (tree == null) return sb.Append("ERR no tree\n").ToString();
                sb.Append("ChangeScene=").Append(tree.ChangeScene("res://Player.tscn")).Append('\n');
                InvalidateRound();
                sb.Append("now=").Append(tree.CurrentScene?.GetName() ?? "null").Append('\n');
                sb.Append("note=场景切换后请轮询 view 直到 Solver 就绪\n");
            }
            catch (Exception e) { sb.Append("EX ").Append(e.GetType().Name).Append(": ").Append(e.Message).Append('\n'); }
            return sb.ToString();
        }

        /// 检查 Solver 内部是否持有完整答案（人类不可见的信息）
        static string LeakCheck()
        {
            var grid = GetGrid();
            if (grid == null) return "ERR no grid\n";
            var sb = new StringBuilder();
            // 2 代的 Solver 可能为 null（尚未初始化），先直接看 PuzzleGrid.Problem
            var raw = grid.GetType().GetProperty("Problem")?.GetValue(grid);
            var src = "PuzzleGrid.Problem";
            if (raw == null)
            {
                var solver = grid.GetType().GetProperty("Solver")?.GetValue(grid);
                if (solver != null)
                {
                    raw = solver.GetType().GetProperty("RawProblem")?.GetValue(solver);
                    src = "Solver.RawProblem";
                }
            }
            if (raw == null) return "ERR 找不到答案盘面\n";

            sb.Append(src).Append("（含完整答案）:\n");
            // 注意：数组是 [行, 列]，所以 GetLength(0)=行数、GetLength(1)=列数。
            // 早期把二者当「宽/高」用，非正方形盘面（[2E]/[2L] 的 5x10 等）
            // 会打印成转置形状，数雷数时容易多算。
            if (raw is char[,] c)
            {
                int rows = c.GetLength(0), cols = c.GetLength(1);
                for (int r = 0; r < rows; r++)
                {
                    sb.Append("  ");
                    for (int cc = 0; cc < cols; cc++) sb.Append(c[r, cc]);
                    sb.Append('\n');
                }
            }
            else if (raw is string[,] s)
            {
                int rows = s.GetLength(0), cols = s.GetLength(1);
                for (int r = 0; r < rows; r++)
                {
                    sb.Append("  ");
                    for (int cc = 0; cc < cols; cc++) sb.Append(s[r, cc]).Append(' ');
                    sb.Append('\n');
                }
            }
            else sb.Append("  未知类型 ").Append(raw.GetType().Name).Append('\n');

            sb.Append("\n注：这是含答案的内部盘面，人类看不到。\n");
            return sb.ToString();
        }

        /// 当前关卡的规则说明
        static string Rules()
        {
            var sb = new StringBuilder();
            try
            {
                var grid = GetGrid();
                if (grid == null) return "ERR no grid\n";

                // 关卡集名（如 [C][T]）来自 PuzzleGrid.FileName 的前缀
                var ty = grid.GetType();
                var id = ty.GetProperty("FileName")?.GetValue(grid) as string;
                sb.Append("puzzle=").Append(id).Append('\n');

                // RuleTexts 节点里是渲染好的规则文本
                var player = GetPlayer();
                if (player != null)
                {
                    var rt = FindByName(player, "RuleTexts");
                    if (rt != null)
                    {
                        foreach (var c in rt.GetChildren())
                        {
                            var n = c as Node;
                            if (n == null) continue;
                            var lb = n as Label;
                            if (lb != null && !string.IsNullOrEmpty(lb.Text))
                                sb.Append(lb.Text).Append('\n');
                            var rl = n as RichTextLabel;
                            if (rl != null && !string.IsNullOrEmpty(rl.Text))
                                sb.Append(rl.Text).Append('\n');
                        }
                    }
                    else sb.Append("(no RuleTexts node)\n");
                }
            }
            catch (Exception e) { sb.Append("EX ").Append(e.Message).Append('\n'); }
            return sb.ToString();
        }

        /// 把 Solver 侧的初始状态（含 '#'）和 Grid.State 并列打出，确认字符语义
        static string RawStateDump()
        {
            var grid = GetGrid();
            if (grid == null) return "ERR no grid\n";
            var sb = new StringBuilder();
            var ty = grid.GetType();
            var solver = ty.GetProperty("Solver")?.GetValue(grid);
            var state = ty.GetProperty("State")?.GetValue(grid) as char[,];
            sb.Append("Grid.State:\n");
            PrintArr(state, sb);
            if (solver != null)
            {
                var init = solver.GetType().GetMethod("GetInitialState", Type.EmptyTypes)?.Invoke(solver, null) as char[,];
                sb.Append("Solver.GetInitialState():\n");
                PrintArr(init, sb);
                var raw = solver.GetType().GetProperty("RawProblem")?.GetValue(solver) as char[,];
                sb.Append("Solver.RawProblem:\n");
                PrintArr(raw, sb);
            }
            return sb.ToString();
        }

        /// 请求游戏重绘棋盘
        static string ForceRedraw()
        {
            var grid = GetGrid();
            if (grid == null) return "ERR no grid\n";
            try
            {
                var m = grid.GetType().GetMethod("Update", Type.EmptyTypes)
                        ?? grid.GetType().GetMethod("UpdatePuzzleGrid", Type.EmptyTypes);
                if (m != null && m.DeclaringType == grid.GetType()) { m.Invoke(grid, null); return "updated via " + m.Name + "\n"; }
                (grid as CanvasItem)?.Update();
                var player = GetPlayer();
                if (player != null)
                {
                    var um = player.GetType().GetMethod("UpdatePuzzleGrid", Type.EmptyTypes);
                    if (um != null) { um.Invoke(player, null); return "player.UpdatePuzzleGrid\n"; }
                }
                return "requested\n";
            }
            catch (Exception e) { return "EX " + e.Message + "\n"; }
        }

        static string ClickInfo()
        {
            var grid = GetGrid();
            if (grid == null) return "ERR no grid\n";
            var solver = grid.GetType().GetProperty("Solver")?.GetValue(grid);
            if (solver == null) return "ERR no solver\n";
            var sb = new StringBuilder();
            var ty = solver.GetType();
            var st = grid.GetType().GetProperty("State")?.GetValue(grid) as char[,];
            var raw = ty.GetProperty("RawProblem")?.GetValue(solver) as char[,];
            sb.Append("state:\n");
            PrintArr(st, sb);
            sb.Append("raw(答案):\n");
            PrintArr(raw, sb);

            var pp = ty.GetProperty("PaperPuzzle");
            if (pp != null) sb.Append("paperPuzzle=").Append(pp.GetValue(solver)).Append('\n');
            var mc = ty.GetProperty("MineCount");
            if (mc != null) sb.Append("mineCount=").Append(mc.GetValue(solver)).Append('\n');
            return sb.ToString();
        }

        static void PrintArr(char[,] a, StringBuilder sb)
        {
            if (a == null) { sb.Append("  null\n"); return; }
            int w = a.GetLength(0), h = a.GetLength(1);
            sb.Append("  ").Append(w).Append('x').Append(h).Append('\n');
            for (int y = 0; y < h; y++)
            {
                sb.Append("  ");
                for (int x = 0; x < w; x++) sb.Append(a[x, y]);
                sb.Append('\n');
            }
        }

        static string Flag(string[] p)
        {
            if (p.Length < 3) return "ERR usage: flag x y\n";
            return Click(new[] { "click", p[1], p[2], "flag" });
        }

        static string ClickJson(string s)
        {
            return "ERR clickjson unsupported\n";
        }
    }
}
