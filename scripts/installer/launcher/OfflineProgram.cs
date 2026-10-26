using System;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace MiniMaxBootstrap {
    public static class Program {
        public static string FindRoot(){return Engine.Detect();}
        public static string CreateOfflineShortcut(string root,string desktop=null){
            desktop=desktop??Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            Directory.CreateDirectory(desktop);root=Path.GetFullPath(root).TrimEnd('\\');
            string executable=Engine.Safe(root,"MiniMax-H3-Workbench.exe");
            Type type=Type.GetTypeFromProgID("WScript.Shell");object shell=Activator.CreateInstance(type),link=null;
            try{
                for(int index=1;index<=100;index++){
                    string name="MiniMax H3 离线创作"+(index==1?"":" ("+index+")")+".lnk";
                    string path=Path.Combine(desktop,name);
                    link=type.InvokeMember("CreateShortcut",BindingFlags.InvokeMethod,null,shell,new object[]{path});
                    Type linkType=link.GetType();
                    string previous=linkType.InvokeMember("TargetPath",BindingFlags.GetProperty,null,link,null) as string;
                    if(File.Exists(path) && !String.Equals(previous,executable,StringComparison.OrdinalIgnoreCase)){
                        Marshal.FinalReleaseComObject(link);link=null;continue;
                    }
                    linkType.InvokeMember("TargetPath",BindingFlags.SetProperty,null,link,new object[]{executable});
                    linkType.InvokeMember("WorkingDirectory",BindingFlags.SetProperty,null,link,new object[]{root});
                    linkType.InvokeMember("Description",BindingFlags.SetProperty,null,link,new object[]{"直接启动已补齐的工作台，无需在线安装引导器"});
                    linkType.InvokeMember("Save",BindingFlags.InvokeMethod,null,link,null);
                    return path;
                }
                throw new IOException("桌面已有过多同名入口，请直接运行工作台主程序。");
            }finally{if(link!=null)Marshal.FinalReleaseComObject(link);Marshal.FinalReleaseComObject(shell);}
        }
        [STAThread] public static int Main(string[] args){
            try{var manifest=Engine.Embedded();Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);Application.Run(new LauncherForm(manifest,false));return 0;}
            catch(Exception error){MessageBox.Show(error.Message,"MiniMax H3 离线补齐",MessageBoxButtons.OK,MessageBoxIcon.Error);return 1;}
        }
    }
}
