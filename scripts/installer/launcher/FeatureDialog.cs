using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Linq;
using System.Windows.Forms;

namespace MiniMaxBootstrap {
    public sealed class FeatureDialog:Form {
        readonly GlowSwitch[] switches;
        readonly GlowSwitch force=new GlowSwitch();
        readonly bool dark;
        public string[] Features {get;private set;}
        public bool ForceRuntime {get;private set;}
        static readonly string[] Keys={"h3","reference","image","background","clone"};
        public FeatureDialog(string[] selected,bool forceRuntime,bool darkMode,Manifest manifest) {
            dark=darkMode;ClientSize=new Size(664,650);FormBorderStyle=FormBorderStyle.None;StartPosition=FormStartPosition.CenterParent;DoubleBuffered=true;AutoScaleMode=AutoScaleMode.None;
            BackColor=dark?Color.FromArgb(27,27,27):Color.FromArgb(247,248,246);ForeColor=dark?Color.FromArgb(240,238,233):Color.FromArgb(34,43,38);
            using(var path=LauncherForm.Round(new RectangleF(0,0,664,650),20))Region=new Region(path);
            Text="选择创作功能";AccessibleName=Text;
            string[] titles={"本地 H3 视频生成","参考视频 Ref2VA","本地 Qwen 图片创作","图片透明背景处理","深度预处理与 2× 超分"};
            string[] descriptions={"视频模型约 52 GiB，需要兼容的 NVIDIA 显卡。","在本地视频基础上，额外下载约 20 GiB 参考模型。","按需下载图片模型，支持本地生图与图片编辑。","自动准备隔离环境与抠图模型。","为云端或本地作品补齐深度与超分辅助资源。"};
            switches=new GlowSwitch[Keys.Length];
            for(int i=0;i<Keys.Length;i++) {
                var toggle=new GlowSwitch {Text=titles[i],Dark=dark,BackColor=BackColor,Checked=selected.Contains(Keys[i]),Name="feature-"+Keys[i]};
                toggle.SetBounds(38,110+i*64,586,40);switches[i]=toggle;Controls.Add(toggle);
                var label=new Label {Text=descriptions[i],ForeColor=dark?Color.FromArgb(167,166,162):Color.FromArgb(110,119,113),Font=new Font("Microsoft YaHei UI",9),AutoSize=false};label.SetBounds(103,146+i*64,510,23);Controls.Add(label);
            }
            switches[1].CheckedChanged+=(s,e)=> {if(switches[1].Checked)switches[0].Checked=true;};
            switches[0].CheckedChanged+=(s,e)=> {if(!switches[0].Checked)switches[1].Checked=false;};
            switches[3].CheckedChanged+=(s,e)=> {if(switches[3].Checked)switches[2].Checked=true;};
            switches[2].CheckedChanged+=(s,e)=> {if(!switches[2].Checked)switches[3].Checked=false;};
            force.Text="重新安装基础环境";force.Checked=forceRuntime;force.Dark=dark;force.BackColor=BackColor;force.SetBounds(38,452,586,40);Controls.Add(force);
            var note=new Label {Text="仅在环境严重损坏时开启；配置、作品和已有模型会保留。",Font=new Font("Microsoft YaHei UI",9),ForeColor=dark?Color.FromArgb(167,166,162):Color.FromArgb(110,119,113)};note.SetBounds(103,489,510,23);Controls.Add(note);
            var apply=new SoftButton {Text="保存选择  →",Primary=true,Dark=dark,BackColor=BackColor};apply.SetBounds(462,582,160,44);apply.Click+=(s,e)=> {Features=Keys.Where((key,i)=>switches[i].Checked).ToArray();ForceRuntime=force.Checked;DialogResult=DialogResult.OK;Close();};Controls.Add(apply);
            var cancel=new SoftButton {Text="取消",Dark=dark,BackColor=BackColor};cancel.SetBounds(342,582,104,44);cancel.Click+=(s,e)=> {DialogResult=DialogResult.Cancel;Close();};Controls.Add(cancel);
            var close=new SoftButton {Glyph=ButtonGlyph.Close,Dark=dark,BackColor=BackColor,AccessibleName="关闭功能配置"};close.SetBounds(602,27,28,28);close.Click+=(s,e)=>Close();Controls.Add(close);
            AcceptButton=apply;CancelButton=cancel;
        }
        protected override void OnPaint(PaintEventArgs e) {
            base.OnPaint(e);var g=e.Graphics;g.SmoothingMode=SmoothingMode.AntiAlias;Color muted=dark?Color.FromArgb(167,166,162):Color.FromArgb(110,119,113);
            using(var path=LauncherForm.Round(new RectangleF(.5f,.5f,663,649),20))using(var pen=new Pen(dark?Color.FromArgb(57,62,58):Color.FromArgb(216,226,218)))g.DrawPath(pen,path);
            using(var font=new Font("Microsoft YaHei UI",23,FontStyle.Regular,GraphicsUnit.Pixel))using(var brush=new SolidBrush(ForeColor))g.DrawString("为你的创作，准备刚好所需。",font,brush,38,28);
            using(var font=new Font("Microsoft YaHei UI",12,GraphicsUnit.Pixel))using(var brush=new SolidBrush(muted)) {
                g.DrawString("云端创作始终可用，本地功能可以现在选择，也可以以后补齐。",font,brush,40,75);
                g.DrawString("首次启用本地功能，另需约 4 GB 基础运行时。",font,brush,42,541);
            }
        }
    }
    public sealed class LogDialog:Form {
        readonly TextBox text=new TextBox();
        public LogDialog(string value,bool dark) {
            Text="安装与修复详情";ClientSize=new Size(800,500);StartPosition=FormStartPosition.CenterParent;BackColor=dark?Color.FromArgb(27,27,27):Color.FromArgb(247,248,246);
            FormBorderStyle=FormBorderStyle.FixedToolWindow;
            var title=new Label {Text="安装与修复详情",Font=new Font("Microsoft YaHei UI",15),ForeColor=dark?Color.FromArgb(240,238,233):Color.FromArgb(34,43,38)};title.SetBounds(24,22,600,36);Controls.Add(title);
            text.Multiline=true;text.ReadOnly=true;text.ScrollBars=ScrollBars.Vertical;text.BorderStyle=BorderStyle.None;text.Font=new Font("Consolas",10);text.BackColor=dark?Color.FromArgb(35,39,36):Color.White;text.ForeColor=dark?Color.FromArgb(218,229,220):Color.FromArgb(34,43,38);text.Text=value;text.SetBounds(24,74,752,350);Controls.Add(text);
            var copy=new SoftButton {Text="复制全部",Dark=dark,BackColor=BackColor};copy.SetBounds(624,444,152,40);copy.Click+=(s,e)=>Clipboard.SetText(text.Text.Length>0?text.Text:"尚无维护日志");Controls.Add(copy);
        }
        public void Append(string line) {text.AppendText(line);}
    }
}
