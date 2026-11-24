using System;
using System.Drawing;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Windows.Forms;
using Microsoft.Win32;

internal static class Program
{
    private const string Caption = "MiniMax H3 工作流授权";

    [STAThread]
    private static int Main(string[] args)
    {
        bool quiet = args.Length == 1 && args[0] == "--quiet";
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try
        {
            string device = GetDeviceCode();
#if UNLOCK
            if (device != Grant.Device)
            {
                if (!quiet) MessageBox.Show("此程序签发给另一台设备，请提交本机设备码重新签发。", Caption,
                    MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return 2;
            }
            InstallGrant(device);
            if (!quiet) MessageBox.Show("授权已生效。请重新打开工作台或刷新网页，在视频创作中选择工作流。", Caption,
                MessageBoxButtons.OK, MessageBoxIcon.Information);
#else
            ShowDeviceCode(device);
#endif
            return 0;
        }
        catch (Exception error)
        {
            if (!quiet) MessageBox.Show("无法完成操作。" + Environment.NewLine + error.Message, Caption,
                MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static string GetDeviceCode()
    {
        using (RegistryKey hive = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
        using (RegistryKey key = hive.OpenSubKey(@"SOFTWARE\Microsoft\Cryptography"))
        using (SHA256 sha = SHA256.Create())
        {
            string guid = key == null ? null : key.GetValue("MachineGuid") as string;
            if (String.IsNullOrWhiteSpace(guid)) throw new InvalidOperationException("无法读取 Windows 设备标识。");
            byte[] hash = sha.ComputeHash(Encoding.UTF8.GetBytes("MiniMax-H3/device/v1\n" + guid.Trim().ToLowerInvariant()));
            return BitConverter.ToString(hash).Replace("-", "").ToLowerInvariant();
        }
    }

#if UNLOCK
    private static void InstallGrant(string device)
    {
        using (var verifier = new RSACryptoServiceProvider())
        {
            verifier.PersistKeyInCsp = false;
            verifier.ImportParameters(new RSAParameters {
                Modulus = Convert.FromBase64String(Grant.PublicModulus), Exponent = new byte[] { 1, 0, 1 }
            });
            byte[] message = Encoding.ASCII.GetBytes("MiniMax-H3/adult-video/v1\n" + device);
            if (!verifier.VerifyData(message, "SHA256", Convert.FromBase64String(Grant.Signature)))
                throw new InvalidDataException("签名验证失败，请联系签发者。");
        }
        string profile = Environment.GetEnvironmentVariable("LOCALAPPDATA");
        if (String.IsNullOrWhiteSpace(profile) || !Path.IsPathRooted(profile))
            throw new IOException("无法找到 Windows 用户数据目录。");
        string directory = Path.Combine(profile, "MiniMaxH3", "access");
        Directory.CreateDirectory(directory);
        string target = Path.Combine(directory, "adult-video-v1.sig");
        string temporary = Path.Combine(directory, Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            File.WriteAllText(temporary, Grant.Signature, Encoding.ASCII);
            if (File.Exists(target)) File.Replace(temporary, target, null);
            else File.Move(temporary, target);
        }
        catch (IOException)
        {
            if (!File.Exists(target) || File.ReadAllText(target, Encoding.ASCII) != Grant.Signature) throw;
        }
        finally { File.Delete(temporary); }
    }
#else
    private static void ShowDeviceCode(string device)
    {
        using (var form = new Form())
        {
            form.Text = Caption;
            form.StartPosition = FormStartPosition.CenterScreen;
            form.FormBorderStyle = FormBorderStyle.FixedDialog;
            form.MaximizeBox = false;
            form.MinimizeBox = false;
            form.ClientSize = new Size(558, 132);
            var instructions = new Label { Left = 18, Top = 17, AutoSize = true, Text = "复制下面的设备码并发给授权签发者。" };
            var code = new TextBox { Left = 18, Top = 44, Width = 522, ReadOnly = true, Text = device };
            var copy = new Button { Left = 340, Top = 84, Width = 98, Height = 30, Text = "复制设备码" };
            var close = new Button { Left = 445, Top = 84, Width = 95, Height = 30, Text = "关闭", DialogResult = DialogResult.Cancel };
            copy.Click += delegate { Clipboard.SetText(device); copy.Text = "已复制"; };
            form.Controls.AddRange(new Control[] { instructions, code, copy, close });
            form.AcceptButton = copy;
            form.CancelButton = close;
            form.ShowDialog();
        }
    }
#endif
}
