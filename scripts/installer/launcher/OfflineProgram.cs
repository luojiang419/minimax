using System;
using System.Linq;
using System.Windows.Forms;

namespace MiniMaxBootstrap {
    public static class Program {
        public static string FindRoot(){return Engine.Detect();}
        [STAThread] public static int Main(string[] args){
            try{var manifest=Engine.Embedded();Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);Application.Run(new LauncherForm(manifest,false));return 0;}
            catch(Exception error){MessageBox.Show(error.Message,"MiniMax H3 离线补齐",MessageBoxButtons.OK,MessageBoxIcon.Error);return 1;}
        }
    }
}
