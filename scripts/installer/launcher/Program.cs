using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

namespace MiniMaxBootstrap {
    public static class Program {
        public static string FindRoot() {
            string adjacent=AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
            if(File.Exists(Path.Combine(adjacent,"MiniMax-H3-Workbench.exe"))) return adjacent;
            foreach(var hive in new[]{Registry.CurrentUser,Registry.LocalMachine})
                using(var key=hive.OpenSubKey(@"Software\MiniMaxH3\Launcher")) {
                    string path=key==null?null:key.GetValue("InstallLocation") as string;
                    if(!String.IsNullOrEmpty(path) && Directory.Exists(path)) return path;
                }
            foreach(var hive in new[]{RegistryHive.CurrentUser,RegistryHive.LocalMachine})foreach(var view in new[]{RegistryView.Registry64,RegistryView.Registry32})
                foreach(string id in new[]{"{64B94350-4AC3-4E03-B024-544AACBEEA31}_is1","{A6522A82-D14F-4844-B805-E61F8C423E69}_is1"})
                    using(var registry=RegistryKey.OpenBaseKey(hive,view))
                    using(var key=registry.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\"+id)) {
                        string path=key==null?null:key.GetValue("InstallLocation") as string;
                        if(!String.IsNullOrEmpty(path) && Directory.Exists(path) && !Directory.Exists(Path.Combine(path,".git")) && File.Exists(Path.Combine(path,"MiniMax-H3-Workbench.exe")))return path;
                    }
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"MiniMax H3");
        }
        public static void CreateShortcuts(string root) {
            using(var key=Registry.CurrentUser.CreateSubKey(@"Software\MiniMaxH3\Launcher")) key.SetValue("InstallLocation",root);
            Type shellType=Type.GetTypeFromProgID("WScript.Shell");
            dynamic shell=Activator.CreateInstance(shellType);
            foreach(string name in new[]{"MiniMax H3 工作台","MiniMax H3 检查与修复"}) {
                string desktop=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),name+".lnk");
                dynamic link=shell.CreateShortcut(desktop);
                link.TargetPath=Path.Combine(root,"MiniMax-H3-Launcher.exe");
                link.Arguments=name.EndsWith("检查与修复")?"--repair":"--launch";
                link.WorkingDirectory=root; link.Save();
            }
        }
        [STAThread] public static int Main(string[] args) {
            ServiceSetup();
            try {
                var manifest=Engine.Embedded();
                Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new LauncherForm(manifest,args.Contains("--launch")));
                return 0;
            } catch(Exception error) { MessageBox.Show(error.Message,"MiniMax H3 启动器",MessageBoxButtons.OK,MessageBoxIcon.Error); return 1; }
        }
        public static void ServiceSetup() {
            System.Net.ServicePointManager.SecurityProtocol=System.Net.SecurityProtocolType.Tls12;
            System.Net.ServicePointManager.DefaultConnectionLimit=8;
        }
    }
}
