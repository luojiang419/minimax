using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace MiniMaxBootstrap {
    public sealed class LauncherForm:Form {
        readonly Manifest manifest;
        readonly TextBox directory=new TextBox();
        readonly SoftButton browse=new SoftButton(),check=new SoftButton(),run=new SoftButton {Primary=true},pause=new SoftButton(),configure=new SoftButton(),details=new SoftButton();
        readonly SoftButton close=new SoftButton {Glyph=ButtonGlyph.Close},minimize=new SoftButton {Glyph=ButtonGlyph.Minimize},theme=new SoftButton();
        readonly DiskStrip disks=new DiskStrip(true);
        readonly SvgMotion artwork=new SvgMotion();
        readonly SvgMotion celebration=new SvgMotion("celebration.svg");
        readonly Stopwatch celebrationClock=new Stopwatch();
        readonly System.Windows.Forms.Timer animation=new System.Windows.Forms.Timer {Interval=33};
        readonly Stopwatch clock=new Stopwatch();
        readonly StringBuilder history=new StringBuilder();
        Bitmap brand,diskIcon;
        LogDialog logDialog;
        CancellationTokenSource cancellation;
        string[] features=(string[])Engine.AllFeatures.Clone();
        string completedRoot;
        string view="idle",statusTitle="一切准备，交给我们。",statusDetail="选好位置后开始，自动检查并补齐应用、依赖与模型。";
        bool dark=true,running,forceRuntime;
        int phase;
        double fraction;
        long downloaded,total;
        readonly bool autoStart;
        public double? ArtworkPreviewSeconds {get;set;}
        public bool IsAnimationRunning {get {return animation.Enabled;}}
        public string CurrentView {get {return view;}}
        public string[] SelectedFeatures {get {return (string[])features.Clone();}}
        public Color Paper {get {return dark?Color.FromArgb(27,27,27):Color.FromArgb(247,248,246);}}
        Color Ink {get {return dark?Color.FromArgb(240,238,233):Color.FromArgb(34,43,38);}}
        Color Muted {get {return dark?Color.FromArgb(167,166,162):Color.FromArgb(110,119,113);}}
        Color Accent {get {return dark?Color.FromArgb(121,201,158):Color.FromArgb(48,135,89);}}
        Color Edge {get {return dark?Color.FromArgb(57,62,58):Color.FromArgb(216,226,218);}}
        Color Panel {get {return dark?Color.FromArgb(35,39,36):Color.FromArgb(236,242,237);}}
        [DllImport("user32.dll")] static extern bool ReleaseCapture();
        [DllImport("user32.dll")] static extern IntPtr SendMessage(IntPtr handle,int message,IntPtr wParam,IntPtr lParam);
        public static GraphicsPath Round(RectangleF rect,float radius) {
            var path=new GraphicsPath();float d=Math.Min(radius*2,Math.Min(rect.Width,rect.Height));
            if(d<=0) {path.AddRectangle(rect);return path;}
            path.AddArc(rect.X,rect.Y,d,d,180,90);path.AddArc(rect.Right-d,rect.Y,d,d,270,90);path.AddArc(rect.Right-d,rect.Bottom-d,d,d,0,90);path.AddArc(rect.X,rect.Bottom-d,d,d,90,90);path.CloseFigure();return path;
        }
        public LauncherForm(Manifest value,bool launch,bool automaticInspection=true) {
            manifest=value;autoStart=launch;
            Text="MiniMax H3 · 安装与修复";ClientSize=new Size(760,860);FormBorderStyle=FormBorderStyle.None;
#if OFFLINE_RESOURCES
            Text=manifest.applicationArchive==null?"MiniMax H3 · 离线模型补齐":"MiniMax H3 · 完整离线安装";
#endif
            StartPosition=FormStartPosition.CenterScreen;AutoScaleMode=AutoScaleMode.None;DoubleBuffered=true;
            Font=new Font("Microsoft YaHei UI",10);BackColor=Paper;AccessibleName="MiniMax H3 安装与修复";
            using(var shape=Round(new RectangleF(0,0,760,860),22))Region=new Region(shape);
            try {
                Icon=Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location);
                using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("brand.png"))using(var image=Image.FromStream(stream))brand=new Bitmap(image);
                using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("disk-local.png"))using(var image=Image.FromStream(stream))diskIcon=new Bitmap(image);
            } catch(ArgumentException) {}
            directory.Name="destination";directory.Text=Program.FindRoot();directory.BorderStyle=BorderStyle.None;
            directory.SetBounds(60,445,525,24);directory.AccessibleName="安装或修复目录";
            Controls.Add(directory);Controls.Add(disks);disks.Name="local-disks";disks.SetBounds(42,254,676,134);
            Add(browse,"更改",604,437,103,36);Add(configure,"高级设置",596,507,110,36);
            Add(check,"仅检查",44,788,114,46);Add(details,"查看详情",170,788,110,46);
            Add(run,"安装并运行  →",548,786,170,48);Add(pause,"暂停",436,788,100,46);pause.Visible=false;
            Add(theme,"",622,28,28,28);Add(minimize,"",658,28,28,28);Add(close,"",694,28,28,28);
            close.AccessibleName="关闭启动器";minimize.AccessibleName="最小化";theme.AccessibleName="切换明暗主题";
            close.Click+=(s,e)=>Close();minimize.Click+=(s,e)=>WindowState=FormWindowState.Minimized;
            theme.Click+=(s,e)=>ApplyTheme(!dark);
#if OFFLINE_RESOURCES
            browse.Click+=(s,e)=> {using(var dialog=new FolderBrowserDialog {Description=manifest.applicationArchive==null?"选择已有工作台所在目录":"选择空文件夹或已有工作台目录",ShowNewFolderButton=manifest.applicationArchive!=null,SelectedPath=directory.Text}) if(dialog.ShowDialog(this)==DialogResult.OK) {directory.Text=dialog.SelectedPath;LoadFeatures();SurveyDrives();}};
#else
            browse.Click+=(s,e)=> {using(var dialog=new FolderBrowserDialog {Description="选择安装或修复目录",ShowNewFolderButton=true,SelectedPath=directory.Text}) if(dialog.ShowDialog(this)==DialogResult.OK) {directory.Text=dialog.SelectedPath;LoadFeatures();SurveyDrives();}};
#endif
            configure.Click+=(s,e)=> {using(var dialog=new FeatureDialog(features,forceRuntime,dark,manifest)) if(dialog.ShowDialog(this)==DialogResult.OK) {features=dialog.Features;forceRuntime=dialog.ForceRuntime;completedRoot=null;SurveyDrives();SetView("idle");}};
            check.Click+=(s,e)=>Begin(false,true);
            run.Click+=(s,e)=> {
                if(completedRoot!=null) {Process.Start(new ProcessStartInfo(Engine.Safe(completedRoot,"MiniMax-H3-Workbench.exe")) {WorkingDirectory=completedRoot,UseShellExecute=true});Close();}
                else Begin(false,false);
            };
            pause.Click+=(s,e)=> {if(running) {cancellation.Cancel();pause.Enabled=false;Append("正在暂停；安装阶段结束后保存进度。");} else Begin(false,false);};
            details.Click+=(s,e)=> {if(logDialog==null || logDialog.IsDisposed)logDialog=new LogDialog(history.ToString(),dark);logDialog.Show(this);logDialog.BringToFront();};
            directory.TextChanged+=(s,e)=> {if(!running) {completedRoot=null;SyncSelection();SetView("idle");}};
            animation.Tick+=(s,e)=> {
                if(view=="celebrating") {if(!ArtworkPreviewSeconds.HasValue && celebrationClock.Elapsed.TotalSeconds>=12)SetView("ready");Invalidate();}
                else {Invalidate(new Rectangle(445,86,285,184));if(running)Invalidate(new Rectangle(42,578,676,138));}
            };
            Shown+=(s,e)=> {directory.DeselectAll();run.Focus();clock.Start();SyncAnimation();if(autoStart)Begin(true,false);
#if OFFLINE_RESOURCES
                else if(automaticInspection && File.Exists(Path.Combine(directory.Text,"MiniMax-H3-Workbench.exe")))Begin(false,true);
#endif
            };
            Resize+=(s,e)=>SyncAnimation();
            FormClosing+=(s,e)=> {if(running) {e.Cancel=true;Append("请先暂停，等待当前安装阶段结束后关闭。");}};
            ApplyTheme(true);LoadFeatures();
#if !OFFLINE_RESOURCES
            if(!File.Exists(Path.Combine(directory.Text,"MiniMax-H3-Workbench.exe"))) {
                var candidate=DriveInfo.GetDrives().Where(d=>d.IsReady && d.DriveType==DriveType.Fixed && d.AvailableFreeSpace>=RequiredSpace()).OrderBy(d=>d.Name.StartsWith("C:")?1:0).ThenByDescending(d=>d.AvailableFreeSpace).FirstOrDefault();
                if(candidate!=null)directory.Text=Path.Combine(candidate.RootDirectory.FullName,"MiniMax H3");
            }
#endif
#if OFFLINE_RESOURCES
            if(manifest.applicationArchive!=null && String.IsNullOrWhiteSpace(directory.Text)) {
                var target=DriveInfo.GetDrives().Where(d=>d.IsReady && d.DriveType==DriveType.Fixed && d.AvailableFreeSpace>=RequiredSpace()).OrderBy(d=>d.Name.StartsWith("C:")?1:0).ThenByDescending(d=>d.AvailableFreeSpace).FirstOrDefault();
                if(target!=null)directory.Text=Path.Combine(target.RootDirectory.FullName,"MiniMax H3");
            }
#endif
            SurveyDrives();SetView("idle");
        }
        void Add(SoftButton button,string text,int x,int y,int width,int height) {button.Text=text;button.SetBounds(x,y,width,height);Controls.Add(button);}
        void ApplyTheme(bool value) {
            dark=value;BackColor=Paper;directory.BackColor=Paper;directory.ForeColor=Ink;
            foreach(var button in Controls.OfType<SoftButton>()) {button.Dark=dark;button.BackColor=Paper;button.Invalidate();}
            configure.BackColor=Panel;
            theme.Glyph=dark?ButtonGlyph.Sun:ButtonGlyph.Moon;disks.SetTheme(dark);Invalidate();
        }
        void LoadFeatures() {try {var state=Engine.ReadState(directory.Text);features=state.selectionVersion>=2 && state.features!=null?state.features:(string[])Engine.AllFeatures.Clone();}catch(IOException) {features=(string[])Engine.AllFeatures.Clone();}
#if OFFLINE_RESOURCES
            features=features.Where(f=>manifest.models.Any(m=>m.feature==f)).ToArray();
#endif
        }
        long RequiredSpace() {
#if OFFLINE_RESOURCES
            return Engine.RequiredSpace(directory.Text,manifest,features);
#else
            long weights=manifest.models.Where(m=>features.Contains(m.feature)).Sum(m=>m.size);
            long largest=manifest.models.Where(m=>features.Contains(m.feature)).Select(m=>m.size).DefaultIfEmpty(0).Max();
            return features.Length==0?512L*1024*1024:weights+largest+16L*1024*1024*1024+manifest.supplementalBytes;
#endif
        }
        void SurveyDrives() {
            foreach(Control control in disks.Controls.Cast<Control>().ToArray())control.Dispose();disks.Controls.Clear();
            foreach(var drive in DriveInfo.GetDrives().Where(d=>d.DriveType==DriveType.Fixed && d.IsReady)) {
                var data=new InstallDrive {root=drive.RootDirectory.FullName,free=drive.AvailableFreeSpace,ready=true};
                var card=new DiskCard(data,diskIcon,dark,(data.free/1073741824.0).ToString("F1")+" GiB 可用") {Size=new Size(156,130),Margin=new Padding(0,0,12,0)};
#if OFFLINE_RESOURCES
                card.Enabled=manifest.applicationArchive==null || data.free>=RequiredSpace();
                card.Click+=(s,e)=> {if(manifest.applicationArchive!=null){directory.Text=Path.Combine(data.root,"MiniMax H3");LoadFeatures();SyncSelection();}else{statusDetail="请通过“更改”选择已安装的工作台目录；安装盘需预留约 "+(RequiredSpace()/1073741824.0).ToString("F1")+" GiB。";Invalidate();}};
#else
                card.Enabled=data.free>=RequiredSpace();
                card.Click+=(s,e)=> {directory.Text=Path.Combine(data.root,"MiniMax H3");SyncSelection();};
#endif
                disks.Controls.Add(card);
            }
            SyncSelection();
        }
        void SyncSelection() {
            string root=null;try {root=Path.GetPathRoot(Path.GetFullPath(directory.Text));}catch(ArgumentException) {}
            foreach(DiskCard card in disks.Controls)card.SetSelected(String.Equals(card.Drive.root,root,StringComparison.OrdinalIgnoreCase));
            Invalidate();
        }
        string FeatureSummary() {
#if OFFLINE_RESOURCES
            return "离线资源 · RTX 20–50 系运行时 · 约 "+(manifest.models.Where(m=>features.Contains(m.feature)).Sum(m=>m.size)/1073741824.0).ToString("F1")+" GiB 模型";
#else
            if(features.Length==0)return "纯云端创作 · 不下载大型模型";
            if(Engine.AllFeatures.All(f=>features.Contains(f)))return "全部本地功能 · 约 "+(manifest.models.Sum(m=>m.size)/1073741824.0).ToString("F1")+" GiB 模型 · 自动补齐环境";
            string text=String.Join(" · ",features.Select(f=>f=="h3"?"本地视频":f=="reference"?"参考视频":f=="image"?"图片创作":f=="clone"?"深度与超分":"透明背景"));
            return text+(forceRuntime?" · 重装环境":"");
#endif
        }
        void SyncAnimation() {
            bool moving=WindowState!=FormWindowState.Minimized && new[]{"idle","checking","working","downloading","celebrating"}.Contains(view);
            if(view=="celebrating") {if(moving)celebrationClock.Start();else celebrationClock.Stop();}
            if(moving) {clock.Start();animation.Start();} else {animation.Stop();clock.Stop();}
        }
        void SetView(string value) {
            view=value;
            if(value=="idle") {statusTitle="点一下，剩下的交给我们。";statusDetail="去喝杯茶，完整的环境、依赖和模型会自动准备好。";fraction=0;total=0;phase=0;run.Text="一键完整安装  →";}
            else if(value=="checking") {statusTitle="先检查，让创作保持顺畅。";phase=0;}
            else if(value=="downloading" || value=="working") {statusTitle="正在准备你的创作空间。";phase=1;}
            else if(value=="paused") {statusTitle="稍作停留，进度还在。";statusDetail="下载断点已保存，下次继续时自动接上。";run.Text="继续并运行  →";}
            else if(value=="ready") {statusTitle=completedRoot!=null?"尽情享受创作之旅吧～":"一切就绪，开始创作。";phase=2;fraction=1;run.Text=completedRoot!=null?"开始创作  →":"一键完整安装  →";}
            else if(value=="celebrating") {statusTitle="尽情享受创作之旅吧～";statusDetail="环境、依赖、所有所选模型与生成后端均已验收通过。";phase=2;fraction=1;run.Text="开始创作  →";celebrationClock.Restart();}
            else if(value=="error") {statusTitle="暂时未能完成准备。";run.Text="重试并运行  →";}
            else if(value=="repair-needed") {statusTitle="已完成检查，有资源需要补齐。";run.Text="修复并运行  →";phase=0;}
#if OFFLINE_RESOURCES
            if(value=="idle") {statusDetail=String.IsNullOrWhiteSpace(directory.Text)?"尚未识别安装路径，点击“更改”选择已有工作台。":"核对原安装目录，开始后自动关闭工作台并离线补齐。";run.Text="离线补齐  →";}
            if(value=="paused") {statusDetail="已完成文件会保留，继续后补齐剩余资源。";run.Text="继续离线补齐 →";}
            if(value=="ready" && completedRoot==null)run.Text="离线补齐  →";
            if(value=="celebrating")statusDetail="离线模型与配套环境已补齐，CUDA 小运算检查通过。";
            if(value=="error")run.Text="重试离线补齐 →";
            if(value=="repair-needed")run.Text="开始离线补齐 →";
            if(manifest.applicationArchive!=null && value=="idle"){statusTitle="完整工作台，一次准备好。";statusDetail="应用、运行时与全部模型均来自本地分卷，无需联网下载。";run.Text="完整离线安装 →";}
            if(manifest.applicationArchive!=null && (value=="repair-needed" || (value=="ready" && completedRoot==null)))run.Text="完整离线安装 →";
            if(File.Exists(Path.Combine(directory.Text,"MiniMax-H3-Workbench.exe")) && (value=="idle" || value=="repair-needed"))run.Text="自动补齐缺项 →";
#endif
            SyncAnimation();Invalidate();
        }
        public void SetPreview(string state,double progress=0) {
            SetView(state);fraction=state=="idle" || state=="checking"?0:state=="ready" || state=="celebrating"?1:progress;downloaded=(long)(fraction*4050939307L);total=state=="idle" || state=="checking"?0:4050939307L;
            if(state=="downloading")statusDetail="正在从魔塔下载基础运行环境，已有文件会自动复用。";
            if(state=="ready" || state=="celebrating")statusDetail="环境、依赖、所有所选模型与生成后端均已验收通过。";
            if(state=="error")statusDetail="网络连接中断，下载进度已保留。检查网络后可以继续。";
            if(state=="checking")statusDetail="正在检查本地环境和所需模型，已有模型直接复用。";
#if OFFLINE_RESOURCES
            if(state=="downloading")statusDetail="正在从本地离线分卷安装模型，已有完整模型直接复用。";
            if(state=="error")statusDetail="离线分卷缺失或不完整，请确认所有 BIN 与 EXE 放在一起。";
            if(state=="ready" || state=="celebrating")statusDetail="离线模型与配套环境已补齐，CUDA 小运算检查通过。";
#endif
            Invalidate();
        }
        public void SetPreviewTheme(bool value) {ApplyTheme(value);}
        static void TextAt(Graphics g,string text,float size,Color color,RectangleF rect,bool bold=false) {
            using(var font=new Font("Microsoft YaHei UI",size,bold?FontStyle.Bold:FontStyle.Regular,GraphicsUnit.Pixel))
            using(var brush=new SolidBrush(color))using(var format=new StringFormat {Trimming=StringTrimming.EllipsisCharacter,FormatFlags=StringFormatFlags.LineLimit})g.DrawString(text,font,brush,rect,format);
        }
        void TextAt(Graphics g,string text,float size,Color color,float x,float y,float width,bool bold=false) {TextAt(g,text,size,color,new RectangleF(x,y,width,size*2.7f),bold);}
        protected override void OnPaint(PaintEventArgs e) {
            base.OnPaint(e);var g=e.Graphics;g.SmoothingMode=SmoothingMode.AntiAlias;g.TextRenderingHint=System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
            using(var border=Round(new RectangleF(.5f,.5f,759,859),22))using(var pen=new Pen(Edge))g.DrawPath(pen,border);
            if(brand!=null) {var saved=g.Save();using(var circle=new GraphicsPath()) {circle.AddEllipse(42,28,48,48);g.SetClip(circle);g.DrawImage(brand,new Rectangle(42,28,48,48),16,16,96,96,GraphicsUnit.Pixel);}g.Restore(saved);}
            TextAt(g,"MINIMAX H3",16,Ink,102,31,250,true);TextAt(g,"AI 影像创作工作台",11,Muted,103,56,250);
            TextAt(g,"v"+manifest.version,11,Muted,500,39,100);
            bool finished=view=="celebrating" || (view=="ready" && completedRoot!=null);
            TextAt(g,finished?"创作之旅，现在启程。":"让灵感，即刻发生。",30,Ink,42,128,430);
            string subtitle=finished?"你的完整创作环境，已经准备就绪。":"一键准备完整环境，回来就能开始创作。";
#if OFFLINE_RESOURCES
            subtitle=finished?"你的离线创作资源，已经准备就绪。":manifest.applicationArchive!=null?"程序、运行时和全部模型，一次安装就绪。":"为工作台，补齐全部离线资源。";
#endif
            TextAt(g,subtitle,13,Muted,45,176,400);
            artwork.Draw(g,new RectangleF(452,77,276,190),ArtworkPreviewSeconds??clock.Elapsed.TotalSeconds,dark,finished?"ready":view);
#if OFFLINE_RESOURCES
            TextAt(g,"本地磁盘容量",12,Muted,44,230,220);
#else
            TextAt(g,"选择安装位置",12,Muted,44,230,220);
#endif
            TextAt(g,"已有目录可直接检查与修复",11,Muted,507,406,220);
#if OFFLINE_RESOURCES
            TextAt(g,manifest.applicationArchive!=null?"完整工作台安装位置":String.IsNullOrWhiteSpace(directory.Text)?"请选择已有工作台安装目录":"已识别的工作台安装目录",11,Muted,44,406,360);
#else
            TextAt(g,"安装到专用应用文件夹",11,Muted,44,406,360);
#endif
            using(var shape=Round(new RectangleF(42,430,676,50),12))using(var pen=new Pen(Edge))g.DrawPath(pen,shape);
            using(var shape=Round(new RectangleF(42,494,676,66),13))using(var fill=new SolidBrush(Panel))g.FillPath(fill,shape);
            TextAt(g,"完整创作套件",13,Ink,61,505,480,true);TextAt(g,FeatureSummary(),11,Muted,new RectangleF(61,533,513,18));
            using(var shape=Round(new RectangleF(42,578,676,138),17))using(var fill=new SolidBrush(Panel))g.FillPath(fill,shape);
            Color statusInk=view=="error"?(dark?Color.FromArgb(228,170,153):Color.FromArgb(168,76,59)):Ink;
            TextAt(g,statusTitle,17,statusInk,new RectangleF(62,599,548,26),true);
            string amount=view=="ready" || view=="celebrating"?"已就绪":view=="paused"?"已暂停":view=="idle"?"等待开始":view=="error"?"可重试":view=="repair-needed"?"待修复":total>0?"文件 "+Math.Round(fraction*100)+"%":"检查中";
            TextAt(g,amount,11,Muted,625,603,82);
            TextAt(g,statusDetail,12,Muted,new RectangleF(62,638,636,30));
            using(var shape=Round(new RectangleF(62,679,636,4),2))using(var brush=new SolidBrush(dark?Color.FromArgb(57,67,60):Color.FromArgb(214,226,217)))g.FillPath(brush,shape);
            if(fraction>.001)using(var shape=Round(new RectangleF(62,679,(float)(636*fraction),4),2))using(var brush=new SolidBrush(Accent))g.FillPath(brush,shape);
            if(total==0 && running) {float x=62+(float)((clock.Elapsed.TotalSeconds*.22)%1)*554;using(var shape=Round(new RectangleF(x,679,82,4),2))using(var brush=new SolidBrush(Accent))g.FillPath(brush,shape);}
            string foot=total>0 && view=="downloading"?(downloaded/1048576.0).ToString("F1")+" / "+(total/1048576.0).ToString("F1")+" MiB · 支持断点续传":"魔塔与国内镜像 · 按需补齐，已有资源直接复用";
#if OFFLINE_RESOURCES
            foot=total>0?(downloaded/1048576.0).ToString("F1")+" / "+(total/1048576.0).ToString("F1")+" MiB · 从本地分卷安装":"完整离线 · 自动关闭目标工作台 · 已有模型直接复用";
#endif
            TextAt(g,foot,10,Muted,62,694,636);
            string[] labels={"检查环境","准备资源","开始创作"};
#if OFFLINE_RESOURCES
            labels=new[]{"识别安装","离线补齐","开始创作"};
#endif
            for(int i=0;i<3;i++) {
                float x=46+i*229;bool active=i<=phase;using(var fill=new SolidBrush(active?Accent:Edge))g.FillEllipse(fill,x,740,19,19);
                TextAt(g,(i+1).ToString(),10,active?Paper:Muted,x+6,743,18);TextAt(g,labels[i],11,active?Ink:Muted,x+30,742,122);
                if(i<2)using(var pen=new Pen(Edge))g.DrawLine(pen,x+116,750,x+208,750);
            }
            TextAt(g,"保留你的配置、作品与已有模型",10,Muted,44,841,500);
            if(view=="celebrating")celebration.Draw(g,new RectangleF(0,0,760,860),ArtworkPreviewSeconds??celebrationClock.Elapsed.TotalSeconds,dark,view);
        }
        protected override void OnMouseDown(MouseEventArgs e) {base.OnMouseDown(e);if(e.Button==MouseButtons.Left && e.Y<110 && e.X<610) {ReleaseCapture();SendMessage(Handle,0xA1,new IntPtr(2),IntPtr.Zero);}}
        void Append(string message) {
            if(IsDisposed)return;if(InvokeRequired) {BeginInvoke((Action)(()=>Append(message)));return;}
            string line=DateTime.Now.ToString("HH:mm:ss")+" "+message+Environment.NewLine;history.Append(line);
            if(logDialog!=null && !logDialog.IsDisposed)logDialog.Append(line);
            statusDetail=message.Length>160?message.Substring(0,160)+"…":message;
            if(running && message.StartsWith("下载 "))SetView("downloading");
            else if(running && (message.Contains("正在安装") || message.Contains("正在补齐") || message.Contains("正在运行")))SetView("working");
            Invalidate(new Rectangle(42,578,676,138));
        }
        async void Begin(bool launch,bool inspectOnly) {
            if(running)return;string root,cache;
            try {root=Path.GetFullPath(directory.Text).TrimEnd('\\');cache=Engine.Safe(root,"outputs/launcher/cache");}
            catch(Exception error) {statusDetail=error.Message;SetView("error");return;}
            if(root==Path.GetPathRoot(root).TrimEnd('\\') || Directory.Exists(Path.Combine(root,".git"))) {statusDetail="请选择独立安装目录，不能覆盖源码仓库或磁盘根目录。";SetView("error");return;}
#if OFFLINE_RESOURCES
            try {Engine.Guard(root,manifest);}catch(Exception error){statusDetail=error.Message;SetView("error");return;}
#endif
            running=true;cancellation=new CancellationTokenSource();total=0;fraction=0;SetView("checking");
            foreach(Control control in new Control[]{directory,browse,configure,check,run,disks})control.Enabled=false;
            pause.Text="暂停";pause.Visible=true;pause.Enabled=true;
            int inspectionIssues=0;
            try {
                Directory.CreateDirectory(cache);
                await Task.Run(()=> {
                    using(var logfile=new StreamWriter(Path.Combine(cache,"last-attempt.log"),true,new UTF8Encoding(false)) {AutoFlush=true}) {
                        object gate=new object();Engine.Log=message=> {lock(gate)logfile.WriteLine(DateTime.Now.ToString("s")+" "+message);Append(message);};
                        DateTime last=DateTime.MinValue;
                        Engine.Progress=(done,size)=> {if((DateTime.UtcNow-last).TotalMilliseconds<150)return;last=DateTime.UtcNow;BeginInvoke((Action)(()=> {downloaded=done;total=size;fraction=Math.Min(1,(double)done/Math.Max(1,size));if(view!="downloading")SetView("downloading");Invalidate(new Rectangle(42,578,676,138));}));};
                        try {
                            if(inspectOnly)using(Engine.Lock(root)) {
                                var result=Engine.Inspect(root,cache,manifest,features,cancellation.Token);foreach(string issue in result.issues)Engine.Log(issue);
                                inspectionIssues=result.issues.Count;
                                Engine.Log(result.issues.Count==0?"所选功能检查通过，无需修复。":"检查完成，需补齐约 "+(result.bytes/1073741824.0).ToString("F2")+" GiB。点击右侧按钮自动补齐。");
                            } else Engine.Maintain(root,cache,manifest,features,launch,forceRuntime,cancellation.Token);
                        } catch(Exception error) {Engine.Log(error.ToString());throw;}
                        finally {Engine.Log=delegate {};Engine.Progress=delegate {};}
                    }
                });
#if OFFLINE_RESOURCES
                if(!inspectOnly) {
                    try {string shortcut=Program.CreateOfflineShortcut(root);Append("已创建桌面入口："+Path.GetFileNameWithoutExtension(shortcut));}
                    catch(Exception error) {Append("离线补齐已完成；桌面入口未创建，可直接运行工作台主程序。"+error.Message);}
                }
#endif
                if((!inspectOnly && !launch) || (inspectOnly && inspectionIssues==0))completedRoot=root;
                SetView(inspectOnly?(inspectionIssues>0?"repair-needed":"ready"):"celebrating");if(launch) {running=false;Close();}
            } catch(OperationCanceledException) {SetView("paused");}
              catch(Exception error) {statusDetail=error.Message;SetView("error");}
            finally {
                running=false;pause.Visible=view=="paused";pause.Text="继续修复";pause.Enabled=true;
                foreach(Control control in new Control[]{directory,browse,configure,check,run,disks})control.Enabled=true;
                cancellation.Dispose();forceRuntime=false;
            }
        }
        protected override void Dispose(bool disposing) {if(disposing) {animation.Dispose();artwork.Dispose();celebration.Dispose();if(brand!=null)brand.Dispose();if(diskIcon!=null)diskIcon.Dispose();if(logDialog!=null)logDialog.Dispose();}base.Dispose(disposing);}
    }
}
