using System;
using System.Drawing;
using System.IO;
using System.Threading;
using System.Windows.Forms;

namespace MiniMaxBootstrap {
    public static class OfflineHarness {
        [STAThread] public static int Main(string[] args){try{
            Engine.Log=Console.WriteLine;
            if(args[0]=="preview"){
                Directory.CreateDirectory(args[1]);Application.EnableVisualStyles();
                foreach(bool dark in new[]{true,false})foreach(string state in new[]{"idle","checking","downloading","paused","ready","error","celebrating"})
                    using(var form=new LauncherForm(Engine.Embedded(),false)){
                        form.Opacity=0;form.ShowInTaskbar=false;form.Show();Application.DoEvents();form.SetPreviewTheme(dark);form.SetPreview(state,.42);form.ArtworkPreviewSeconds=2.4;
                        using(var image=new Bitmap(form.Width,form.Height)){form.DrawToBitmap(image,form.ClientRectangle);image.Save(Path.Combine(args[1],state+(dark?"-dark.png":"-light.png")));}
                        form.SetPreview("paused");if(form.IsAnimationRunning)throw new Exception("暂停时动画未停止");form.SetPreview("ready");if(form.IsAnimationRunning)throw new Exception("完成时动画未停止");form.SetPreview("downloading");if(!form.IsAnimationRunning)throw new Exception("补齐时动画未运行");form.Close();
                    }
                Console.WriteLine("双主题、七状态及动画门禁通过");return 0;
            }
            var manifest=Engine.Json.Deserialize<Manifest>(File.ReadAllText(args[2]));Engine.Validate(manifest);
            Engine.PackageDirectory=args.Length>3?args[3]:Path.GetDirectoryName(args[2]);
            if(args[0]=="reserve"){Engine.ReserveTarget(args[1],manifest);return 0;}
            if(args[0]=="shortcut"){Console.WriteLine(Program.CreateOfflineShortcut(args[1],args[4]));return 0;}
            if(args[0]=="validate")return 0;
            if(args[0]=="maintain"){Engine.Maintain(args[1],Engine.Safe(args[1],"outputs/launcher/cache"),manifest,Engine.AllFeatures,false,false,CancellationToken.None);return 0;}
            if(args[0]=="read"){
                using(var input=new VolumeStream(Engine.PackageDirectory,manifest.models[0].parts))using(var output=File.Create(args[1]))input.CopyTo(output);
                return 0;
            }
            throw new Exception("未知测试入口");
        }catch(Exception error){Console.Error.WriteLine(error);return 1;}}
    }
}
