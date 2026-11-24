using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Windows.Forms;

internal static class Program
{
    private const string Caption = "MiniMax H3 工作流解锁";

    [STAThread]
    private static int Main(string[] args)
    {
        bool quiet = args.Length == 1 && args[0] == "--quiet";
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try
        {
            InstallGrant();
            if (!quiet) MessageBox.Show("视频工作流已解锁。请重新打开工作台或刷新网页。", Caption,
                MessageBoxButtons.OK, MessageBoxIcon.Information);
            return 0;
        }
        catch (Exception error)
        {
            if (!quiet) MessageBox.Show("无法完成操作。" + Environment.NewLine + error.Message, Caption,
                MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static void InstallGrant()
    {
        using (var verifier = new RSACryptoServiceProvider())
        {
            verifier.PersistKeyInCsp = false;
            verifier.ImportParameters(new RSAParameters {
                Modulus = Convert.FromBase64String(Grant.PublicModulus), Exponent = new byte[] { 1, 0, 1 }
            });
            byte[] message = Encoding.ASCII.GetBytes("MiniMax-H3/adult-video/v2");
            if (!verifier.VerifyData(message, "SHA256", Convert.FromBase64String(Grant.Signature)))
                throw new InvalidDataException("签名验证失败，请联系签发者。");
        }
        string profile = Environment.GetEnvironmentVariable("LOCALAPPDATA");
        if (String.IsNullOrWhiteSpace(profile) || !Path.IsPathRooted(profile))
            throw new IOException("无法找到 Windows 用户数据目录。");
        string directory = Path.Combine(profile, "MiniMaxH3", "access");
        Directory.CreateDirectory(directory);
        string target = Path.Combine(directory, "adult-video-v2.sig");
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
}
