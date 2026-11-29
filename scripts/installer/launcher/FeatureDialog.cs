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
            string[] titles={"本地 H3 视频与基础模型","参考视频 Ref2VA","本地 Qwen 图片创作","图片透明背景处理","完整克隆分析与超分"};
            string[] descriptions={"准备标准视频、Turbo 与编码器；扩展模型在工作台按需下载。","完整准备参考视频生成模型。","完整准备图片生成与编辑模型。","自动准备隔离环境与抠图模型。","包括语义分析、深度、质量分割、SAM2 跟踪与超分。"};
#if OFFLINE_RESOURCES
            descriptions=new[]{"标准、Turbo、VSA 与扩展权重，均从本地安装。","Ref2VA 权重从离线分卷补齐。","图片生成与编辑模型离线补齐。","从本地补齐隔离环境与抠图模型。","语义分析、深度、跟踪、Real-ESRGAN 与 VOSR2。"};
            if(manifest.profile=="basic"){
                titles=new[]{"H3 标准视频","H3 标准参考视频","Qwen 2.1 图片创作","透明背景（使用时自动补齐）","Real-ESRGAN 2× 超分"};
                descriptions=new[]{"标准视频模型、编码器、VAE 和基础 Turbo，离线安装。","预置 Ref2VA，支持标准参考视频生成。","Qwen 2.1 图片生成与编辑模型，离线安装。","此离线包不预装该模型，可在工作台按需选用。","只预置 2× 超分模型；其他超分方式按需补齐。"};
            }
#endif
            switches=new GlowSwitch[Keys.Length];
            for(int i=0;i<Keys.Length;i++) {
                var toggle=new GlowSwitch {Text=titles[i],Dark=dark,BackColor=BackColor,Checked=selected.Contains(Keys[i]),Name="feature-"+Keys[i]};
#if OFFLINE_RESOURCES
                toggle.Enabled=manifest.models.Any(m=>m.feature==Keys[i]);if(!toggle.Enabled)toggle.Checked=false;
#endif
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
#if OFFLINE_RESOURCES
                g.DrawString("选择本次补齐的功能；资源全部来自随附的本地分卷。",font,brush,40,75);
                g.DrawString("自动关闭所选工作台，保留用户配置和作品。",font,brush,42,541);
#else
                g.DrawString("云端创作始终可用，本地功能可以现在选择，也可以以后补齐。",font,brush,40,75);
                g.DrawString("首次启用本地功能，另需约 4 GB 基础运行时。",font,brush,42,541);
#endif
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
