// 章法 · 叙事要素审校台 — 单文件自解压启动器（SFX）
//
// 背景：PyInstaller onefile 的引导程序会在 %TEMP% 下建 _MEIxxxx 目录，并给它设一个
// “仅当前用户”的显式 DACL（不继承父目录 ACE）。在受限沙箱里（写权限来自继承的特殊 SID）
// 该目录不可写，onefile 会报 `Failed to extract VCRUNTIME140.dll: Permission denied`。
// 本启动器改用 .NET 的 ZipFile 在普通可写临时目录解包 onedir 负载（zhangfa_core），
// 再以同一组参数拉起 zhangfa_core.exe 并等待其退出，退出码原样返回。
//
// 负载：编译时内嵌资源 ZhangfaPayload.zip（含 zhangfa_core.exe 与 _internal\）。
// 解压位置：%TEMP%\ZhangfaRuntime\v<BuildInfo.Version>\（解压一次，带 .sfx-ready 标记）。
// 版本戳由 build.ps1 按负载 zip 的 SHA256 前 8 位生成到 BuildInfo.g.cs。

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Windows.Forms;

namespace ZhangfaSfx
{
    internal static class Program
    {
        private const string PayloadResource = "ZhangfaPayload.zip";
        private const string CoreExeName = "zhangfa_core.exe";
        private const string ReadyFlagName = ".sfx-ready";

        [STAThread]
        private static int Main(string[] args)
        {
            bool silent = false;
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--no-window") { silent = true; break; }
            }

            try
            {
                string coreExe = PrepareRuntime(args);
                string runtimeDir = Path.GetDirectoryName(coreExe);

                ProcessStartInfo info = new ProcessStartInfo();
                info.FileName = coreExe;
                info.Arguments = JoinArguments(args);
                info.WorkingDirectory = runtimeDir;
                info.UseShellExecute = false;
                // 把「用户双击的那个 SFX exe」所在目录传给解包后的 core。
                // core 的 sys.executable 位于 ZhangfaRuntime\v<ver> 缓存里，不能拿它
                // 当便携回退目录的锚点，否则升级版本会连同 ZhangfaData 一起被弃用。
                string originalExeDir = GetOriginalExeDir();
                if (!string.IsNullOrEmpty(originalExeDir))
                {
                    info.EnvironmentVariables["ZHANGFA_SFX_EXE_DIR"] = originalExeDir;
                }

                Process child = Process.Start(info);
                if (child == null) { throw new InvalidOperationException("无法启动 " + CoreExeName); }
                child.WaitForExit();
                return child.ExitCode;
            }
            catch (Exception ex)
            {
                string report = "章法启动失败：\r\n" + ex.Message + "\r\n\r\n" + ex;
                WriteErrorLog(ex, args);
                if (!silent)
                {
                    try
                    {
                        MessageBox.Show(report, "章法 · 叙事要素审校台", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    }
                    catch { }
                }
                return 1;
            }
        }

        // 按顺序尝试可写的运行目录：优先临时目录；临时目录不可写时（受限环境 / 清理残留）
        // 回退到 LocalAppData，再回退到 --data-dir 指定的数据目录内，最后尝试 exe 同目录。
        private static string PrepareRuntime(string[] args)
        {
            string[] parents = CandidateRuntimeParents(args);
            List<string> errors = new List<string>();
            for (int i = 0; i < parents.Length; i++)
            {
                string parent = parents[i];
                string runtimeDir = Path.Combine(parent, "v" + BuildInfo.Version);
                try
                {
                    string coreExe = Path.Combine(runtimeDir, CoreExeName);
                    string readyFlag = Path.Combine(runtimeDir, ReadyFlagName);
                    if (!(File.Exists(readyFlag) && File.Exists(coreExe)))
                    {
                        ExtractPayload(runtimeDir);
                    }
                    if (!(File.Exists(readyFlag) && File.Exists(coreExe)))
                    {
                        throw new IOException("解包后未找到 " + CoreExeName);
                    }
                    return coreExe;
                }
                catch (Exception ex)
                {
                    errors.Add(parent + " → " + ex.GetType().Name + ": " + ex.Message);
                }
            }
            throw new InvalidOperationException(
                "无法准备运行目录（已尝试 " + parents.Length + " 处）：\r\n" + string.Join("\r\n", errors.ToArray()));
        }

        private static string[] CandidateRuntimeParents(string[] args)
        {
            List<string> list = new List<string>();
            try { AddUnique(list, Path.Combine(Path.GetTempPath(), "ZhangfaRuntime")); } catch { }
            try
            {
                string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                if (!string.IsNullOrEmpty(local)) { AddUnique(list, Path.Combine(local, "Zhangfa", "runtime")); }
            }
            catch { }
            string dataDir = FindDataDir(args);
            if (!string.IsNullOrEmpty(dataDir))
            {
                try { AddUnique(list, Path.Combine(Path.GetFullPath(dataDir), ".runtime")); } catch { }
            }
            try
            {
                string exeDir = GetOriginalExeDir();
                if (!string.IsNullOrEmpty(exeDir)) { AddUnique(list, Path.Combine(exeDir, "ZhangfaRuntime")); }
            }
            catch { }
            return list.ToArray();
        }

        private static string GetOriginalExeDir()
        {
            try { return Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location); }
            catch { return null; }
        }

        private static void AddUnique(List<string> list, string value)
        {
            for (int i = 0; i < list.Count; i++)
            {
                if (string.Equals(list[i], value, StringComparison.OrdinalIgnoreCase)) { return; }
            }
            list.Add(value);
        }

        private static string FindDataDir(string[] args)
        {
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--data-dir" && i + 1 < args.Length) { return args[i + 1]; }
                if (args[i].StartsWith("--data-dir=", StringComparison.Ordinal)) { return args[i].Substring("--data-dir=".Length); }
            }
            return Environment.GetEnvironmentVariable("ZHANGFA_DATA_DIR");
        }

        private static void WriteErrorLog(Exception ex, string[] args)
        {
            List<string> targets = new List<string>();
            try { targets.Add(Path.Combine(Path.GetTempPath(), "zhangfa-sfx-error.log")); } catch { }
            try
            {
                string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                if (!string.IsNullOrEmpty(local)) { targets.Add(Path.Combine(local, "Zhangfa", "zhangfa-sfx-error.log")); }
            }
            catch { }
            try
            {
                string dataDir = FindDataDir(args);
                if (!string.IsNullOrEmpty(dataDir)) { targets.Add(Path.Combine(Path.GetFullPath(dataDir), "zhangfa-sfx-error.log")); }
            }
            catch { }
            string line = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " " + ex.ToString() + "\r\n";
            for (int i = 0; i < targets.Count; i++)
            {
                try
                {
                    string dir = Path.GetDirectoryName(targets[i]);
                    if (!string.IsNullOrEmpty(dir)) { Directory.CreateDirectory(dir); }
                    File.AppendAllText(targets[i], line, Encoding.UTF8);
                    return;
                }
                catch { }
            }
        }

        private static void ExtractPayload(string runtimeDir)
        {
            string parent = Path.GetDirectoryName(runtimeDir);
            Directory.CreateDirectory(parent);

            string staging = runtimeDir + ".staging-" + Process.GetCurrentProcess().Id.ToString();
            try { if (Directory.Exists(staging)) { Directory.Delete(staging, true); } } catch { }
            Directory.CreateDirectory(staging);

            using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream(PayloadResource))
            {
                if (stream == null)
                {
                    throw new InvalidOperationException("内嵌负载缺失（未找到资源 " + PayloadResource + "）");
                }
                using (ZipArchive archive = new ZipArchive(stream, ZipArchiveMode.Read))
                {
                    ZipFileExtensions.ExtractToDirectory(archive, staging);
                }
            }

            bool moved = false;
            try
            {
                if (Directory.Exists(runtimeDir)) { Directory.Delete(runtimeDir, true); }
                Directory.Move(staging, runtimeDir);
                moved = true;
            }
            catch (Exception)
            {
                if (!File.Exists(Path.Combine(runtimeDir, CoreExeName))) { throw; }
            }
            if (!moved)
            {
                try { Directory.Delete(staging, true); } catch { }
            }
            File.WriteAllText(Path.Combine(runtimeDir, ReadyFlagName), DateTime.Now.ToString("o"));
        }

        // ---- 参数转义（CommandLineToArgvW 规则） --------------------------------

        private static string JoinArguments(string[] args)
        {
            StringBuilder sb = new StringBuilder();
            for (int i = 0; i < args.Length; i++)
            {
                if (i > 0) { sb.Append(' '); }
                sb.Append(QuoteArgument(args[i]));
            }
            return sb.ToString();
        }

        private static string QuoteArgument(string arg)
        {
            if (arg == null) { return "\"\""; }
            if (arg.Length == 0) { return "\"\""; }
            bool needsQuote = arg.IndexOfAny(new char[] { ' ', '\t', '\n', '\v', '"' }) >= 0;
            if (!needsQuote) { return arg; }

            StringBuilder sb = new StringBuilder();
            sb.Append('"');
            int backslashes = 0;
            for (int i = 0; i < arg.Length; i++)
            {
                char c = arg[i];
                if (c == '\\')
                {
                    backslashes++;
                }
                else if (c == '"')
                {
                    sb.Append('\\', backslashes * 2 + 1);
                    sb.Append('"');
                    backslashes = 0;
                }
                else
                {
                    if (backslashes > 0) { sb.Append('\\', backslashes); backslashes = 0; }
                    sb.Append(c);
                }
            }
            if (backslashes > 0) { sb.Append('\\', backslashes * 2); }
            sb.Append('"');
            return sb.ToString();
        }
    }
}
