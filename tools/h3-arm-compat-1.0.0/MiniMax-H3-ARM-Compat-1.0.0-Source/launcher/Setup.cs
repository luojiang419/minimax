using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;

internal static class Setup
{
    private static int Main(string[] args)
    {
        try { Console.OutputEncoding = new UTF8Encoding(false); } catch { }
        string temporary = Path.Combine(Path.GetTempPath(), "h3-arm-compat-" + Guid.NewGuid().ToString("N"));
        try
        {
            Directory.CreateDirectory(temporary);
            string archive = Path.Combine(temporary, "payload.zip");
            using (Stream resource = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
            {
                if (resource == null)
                {
                    Console.Error.WriteLine("Embedded payload is missing.");
                    return 1;
                }
                using (FileStream file = File.Create(archive))
                {
                    resource.CopyTo(file);
                }
            }
            string payload = Path.Combine(temporary, "payload");
            ZipFile.ExtractToDirectory(archive, payload);
            string script = Path.Combine(payload, "tools", "repair.ps1");
            var info = new ProcessStartInfo
            {
                FileName = "powershell.exe",
                Arguments = "-NoLogo -NoProfile -ExecutionPolicy Bypass -File \"" + script + "\"" + BuildArguments(args),
                UseShellExecute = false,
            };
            using (Process process = Process.Start(info))
            {
                process.WaitForExit();
                if (args.Length == 0)
                {
                    Console.WriteLine();
                    Console.WriteLine("Press any key to close this window...");
                    try { Console.ReadKey(true); } catch { }
                }
                return process.ExitCode;
            }
        }
        catch (Exception error)
        {
            Console.Error.WriteLine("ARM compat setup failed: " + error.Message);
            if (args.Length == 0)
            {
                try { Console.ReadKey(true); } catch { }
            }
            return 1;
        }
        finally
        {
            try { if (Directory.Exists(temporary)) Directory.Delete(temporary, true); } catch { }
        }
    }

    private static string BuildArguments(string[] args)
    {
        var builder = new StringBuilder();
        foreach (string argument in args)
        {
            builder.Append(' ');
            if (argument.IndexOf(' ') >= 0 || argument.IndexOf('\t') >= 0)
            {
                builder.Append('"').Append(argument.Replace("\"", "\\\"")).Append('"');
            }
            else
            {
                builder.Append(argument);
            }
        }
        return builder.ToString();
    }
}
