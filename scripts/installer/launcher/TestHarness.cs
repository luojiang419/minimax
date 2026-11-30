// 真实网络和安装事务回归入口，不进入分发构建。
using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace MiniMaxBootstrap {
#if !PREVIEW
    public static class Program {public static void CreateShortcuts(string root) {}}
#endif
    public static class TestHarness {
        [STAThread] public static int Main(string[] args) {
            try {
                System.Net.ServicePointManager.SecurityProtocol=System.Net.SecurityProtocolType.Tls12;
                Engine.Log=Console.WriteLine;
                string operation=args[0];
#if PREVIEW
                if(operation=="preview") {
                    Application.EnableVisualStyles();
                    using(var form=new LauncherForm(Engine.Embedded(),false)) {
                        form.Show();Application.DoEvents();
                        using(var bitmap=new Bitmap(form.Width,form.Height)) {form.DrawToBitmap(bitmap,new Rectangle(0,0,form.Width,form.Height));bitmap.Save(args[1]);}
                        form.Close();
                    }
                    return 0;
                }
                if(operation=="gallery") {
                    Application.EnableVisualStyles();Directory.CreateDirectory(args[1]);
                    foreach(bool dark in new[]{true,false}) foreach(string state in new[]{"idle","checking","downloading","paused","ready","celebrating","error"})
                        using(var form=new LauncherForm(Engine.Embedded(),false)) {
                            form.ShowInTaskbar=false;form.Opacity=0;form.Show();Application.DoEvents();form.SetPreviewTheme(dark);form.SetPreview(state,.42);form.ArtworkPreviewSeconds=2.4;
                            using(var bitmap=new Bitmap(form.Width,form.Height)) {form.DrawToBitmap(bitmap,form.ClientRectangle);bitmap.Save(Path.Combine(args[1],state+(dark?"-dark.png":"-light.png")));}
                            form.Close();
                        }
                    using(var form=new LauncherForm(Engine.Embedded(),false)) {
                        form.ShowInTaskbar=false;form.Opacity=0;form.Show();Application.DoEvents();
                        if(!form.IsAnimationRunning)throw new Exception("空闲动画未启动");
                        if(!Engine.AllFeatures.All(f=>form.SelectedFeatures.Contains(f)))throw new Exception("默认没有选择完整创作环境");
                        form.SetPreview("paused",.42);if(form.IsAnimationRunning)throw new Exception("暂停未停止动画");
                        form.SetPreview("ready",1);if(form.IsAnimationRunning)throw new Exception("完成未停止动画");
                        form.SetPreview("celebrating",1);if(!form.IsAnimationRunning)throw new Exception("完成后没有播放庆祝动画");
                        var celebration=Path.Combine(args[1],"celebration");Directory.CreateDirectory(celebration);
                        for(int i=0;i<24;i++) {
                            form.ArtworkPreviewSeconds=i/4.0;
                            using(var bitmap=new Bitmap(form.Width,form.Height)) {form.DrawToBitmap(bitmap,form.ClientRectangle);bitmap.Save(Path.Combine(celebration,i.ToString("000")+".png"));}
                        }
                        form.ArtworkPreviewSeconds=null;
                        form.SetPreview("downloading",.42);if(!form.IsAnimationRunning)throw new Exception("下载未恢复动画");
                        form.WindowState=FormWindowState.Minimized;Application.DoEvents();if(form.IsAnimationRunning)throw new Exception("最小化未停止动画");
                        form.WindowState=FormWindowState.Normal;Application.DoEvents();
                        if(!form.IsAnimationRunning)throw new Exception("恢复窗口未恢复动画");
                        var frames=Path.Combine(args[1],"animation");Directory.CreateDirectory(frames);
                        for(int i=0;i<36;i++) {
                            form.ArtworkPreviewSeconds=i/6.0;
                            using(var bitmap=new Bitmap(form.Width,form.Height)) {form.DrawToBitmap(bitmap,form.ClientRectangle);bitmap.Save(Path.Combine(frames,i.ToString("000")+".png"));}
                        }
                        form.Close();
                    }
                    foreach(bool dark in new[]{true,false})using(var form=new FeatureDialog(new[]{"h3","reference","image"},false,dark,Engine.Embedded())) {
                        form.ShowInTaskbar=false;form.Opacity=0;form.Show();Application.DoEvents();
                        using(var bitmap=new Bitmap(form.Width,form.Height)) {form.DrawToBitmap(bitmap,form.ClientRectangle);bitmap.Save(Path.Combine(args[1],"features-"+(dark?"dark":"light")+".png"));}form.Close();
                    }
                    using(var form=new FeatureDialog(new string[0],false,true,Engine.Embedded())) {
                        var h3=(GlowSwitch)form.Controls["feature-h3"];var reference=(GlowSwitch)form.Controls["feature-reference"];
                        reference.Checked=true;if(!h3.Checked)throw new Exception("参考视频未联动本地视频");
                        h3.Checked=false;if(reference.Checked)throw new Exception("关闭视频未关闭参考模型");
                        var image=(GlowSwitch)form.Controls["feature-image"];var background=(GlowSwitch)form.Controls["feature-background"];
                        background.Checked=true;if(!image.Checked)throw new Exception("透明背景未联动图片环境");
                        image.Checked=false;if(background.Checked)throw new Exception("关闭图片未关闭透明背景");
                    }
                    Console.WriteLine("原生界面、双主题、6 种状态、36 帧 SVG 及暂停／完成／最小化门禁通过");return 0;
                }
#endif
                if(operation=="safe") {Console.WriteLine(Engine.Safe(args[1],args[2]));return 0;}
                if(operation=="lock") {using(Engine.Lock(args[1])) {using(Engine.Lock(args[1])) {}}return 0;}
                if(operation=="validate") {Engine.Validate(Engine.Json.Deserialize<Manifest>(File.ReadAllText(args[1])));return 0;}
                if(operation=="stub-install") return 1;
                if(operation=="resolve") {
                    var manifest=Engine.Json.Deserialize<Manifest>(File.ReadAllText(args[2]));
                    Engine.ResolveNewerApplication(args[1],manifest,CancellationToken.None);
                    Console.WriteLine(Engine.Json.Serialize(manifest));return 0;
                }
                if(operation=="catalog") {
                    var manifest=Engine.Json.Deserialize<Manifest>(File.ReadAllText(args[2]));
                    Engine.RefreshModelCatalog(args[1],manifest);
                    Console.WriteLine(Engine.Json.Serialize(manifest));return 0;
                }
                if(operation=="maintain" || operation=="maintain-full" || operation=="maintain-daily" || operation=="maintain-launch") {
                    var manifest=Engine.Json.Deserialize<Manifest>(File.ReadAllText(args[3]));
                    Engine.Maintain(args[1],args[2],manifest,operation=="maintain-full" || operation=="maintain-daily"?Engine.AllFeatures:new string[0],operation=="maintain-daily" || operation=="maintain-launch",false,CancellationToken.None);return 0;
                }
                if(operation=="inspect") {
                    Directory.CreateDirectory(args[2]);
                    var manifest=Engine.Json.Deserialize<Manifest>(File.ReadAllText(args[3]));
                    Console.WriteLine(Engine.Json.Serialize(Engine.Inspect(args[1],args[2],manifest,new[]{"h3"},CancellationToken.None)));return 0;
                }
                if(operation=="download") {
                    var asset=Engine.Json.Deserialize<Asset>(File.ReadAllText(args[2]));
                    Console.WriteLine(Engine.Download(args[1],asset,CancellationToken.None));return 0;
                }
                if(operation=="model") {
                    var model=Engine.Json.Deserialize<Model>(File.ReadAllText(args[3]));
                    Engine.InstallModel(args[1],args[2],model,CancellationToken.None);return 0;
                }
                throw new Exception("Unknown operation");
            } catch(Exception error) {Console.Error.WriteLine(error.ToString());return 1;}
        }
    }
}
