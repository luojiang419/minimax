using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text.RegularExpressions;
using System.Xml;
using System.Xml.Linq;

namespace MiniMaxBootstrap {
    // 此播放器只实现本项目 SVG 使用的矢量／SMIL 子集，首次安装无需 WebView2。
    public sealed class SvgMotion : IDisposable {
        readonly XDocument document;
        readonly Dictionary<string,GraphicsPath> paths=new Dictionary<string,GraphicsPath>();
        readonly Dictionary<string,XElement> gradients;
        readonly float canvasWidth,canvasHeight;
        public SvgMotion(string resource="creation-flow.svg") {
            using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream(resource))
            using(var reader=XmlReader.Create(stream,new XmlReaderSettings {DtdProcessing=DtdProcessing.Prohibit,XmlResolver=null})) document=XDocument.Load(reader);
            gradients=document.Descendants().Where(e=>e.Name.LocalName.EndsWith("Gradient")).ToDictionary(e=>(string)e.Attribute("id"));
            var viewBox=Numbers((string)document.Root.Attribute("viewBox"));canvasWidth=viewBox[2];canvasHeight=viewBox[3];
        }
        static float Number(string text,float fallback=0) {float result;return Single.TryParse(text,NumberStyles.Float,CultureInfo.InvariantCulture,out result)?result:fallback;}
        static float[] Numbers(string text) {return Regex.Matches(text??"",@"[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?").Cast<Match>().Select(m=>Number(m.Value)).ToArray();}
        static double Time(XElement animation,double seconds) {
            double duration=Number(((string)animation.Attribute("dur")??"1s").TrimEnd('s'),1);
            double begin=Number(((string)animation.Attribute("begin")??"0s").TrimEnd('s'));
            return Math.Max(0,((seconds-begin)%duration+duration)%duration/duration);
        }
        static float[] Animated(XElement animation,double seconds) {
            string[] values=((string)animation.Attribute("values")??((string)animation.Attribute("from")+";"+(string)animation.Attribute("to"))).Split(';');
            double position=Time(animation,seconds)*(values.Length-1);int index=Math.Min(values.Length-2,(int)position);
            float[] a=Numbers(values[index]),b=Numbers(values[index+1]);double t=position-index;
            if((string)animation.Attribute("type")=="translate") t=(1-Math.Cos(t*Math.PI))/2;
            return a.Select((v,i)=>(float)(v+(b[Math.Min(i,b.Length-1)]-v)*t)).ToArray();
        }
        static float Value(XElement element,string name,double seconds,float fallback=0) {
            var animation=element.Elements().FirstOrDefault(e=>e.Name.LocalName=="animate" && (string)e.Attribute("attributeName")==name);
            return animation==null?Number((string)element.Attribute(name),fallback):Animated(animation,seconds)[0];
        }
        static readonly Dictionary<string,Color> DarkPalette=Palette(true),LightPalette=Palette(false);
        static Dictionary<string,Color> Palette(bool dark) {
            return new Dictionary<string,Color> {
                {"accent",dark?Color.FromArgb(121,201,158):Color.FromArgb(48,135,89)},
                {"accent2",dark?Color.FromArgb(140,217,190):Color.FromArgb(67,157,120)},
                {"ink",dark?Color.FromArgb(240,238,233):Color.FromArgb(34,43,38)},
                {"surface",dark?Color.FromArgb(30,34,32):Color.FromArgb(242,247,243)},
                {"raised",dark?Color.FromArgb(41,51,46):Color.FromArgb(224,237,229)},
                {"edge",dark?Color.FromArgb(69,88,75):Color.FromArgb(158,186,168)},
                {"dim",dark?Color.FromArgb(96,117,105):Color.FromArgb(121,153,133)}
            };
        }
        static Color ColorOf(string name,bool dark,int alpha=255) {
            bool variable=name!=null && name.StartsWith("var(--");
            Color color=variable?(dark?DarkPalette:LightPalette)[name.Substring(6,name.IndexOf(')')-6)]:ColorTranslator.FromHtml(name??"#000000");
            return Color.FromArgb(Math.Max(0,Math.Min(255,alpha)),color);
        }
        GraphicsPath PathFor(string data) {
            GraphicsPath path;if(paths.TryGetValue(data,out path)) return path;
            path=new GraphicsPath();var tokens=Regex.Matches(data,@"[MLCQZmlcqz]|[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?").Cast<Match>().Select(m=>m.Value).ToArray();
            int i=0;char command='M';PointF current=new PointF();
            while(i<tokens.Length) {
                if(Char.IsLetter(tokens[i][0])) command=tokens[i++][0];
                if(command=='Z' || command=='z') {path.CloseFigure();continue;}
                int count=command=='C'?6:command=='Q'?4:2;
                if(i+count>tokens.Length) throw new InvalidDataException("SVG 路径不完整");
                float[] n=tokens.Skip(i).Take(count).Select(v=>Number(v)).ToArray();i+=count;
                if(command=='M') {path.StartFigure();current=new PointF(n[0],n[1]);command='L';}
                else if(command=='L') {var next=new PointF(n[0],n[1]);path.AddLine(current,next);current=next;}
                else if(command=='C') {path.AddBezier(current,new PointF(n[0],n[1]),new PointF(n[2],n[3]),new PointF(n[4],n[5]));current=new PointF(n[4],n[5]);}
                else if(command=='Q') {
                    var end=new PointF(n[2],n[3]);path.AddBezier(current,new PointF(current.X+(n[0]-current.X)*2/3,current.Y+(n[1]-current.Y)*2/3),new PointF(end.X+(n[0]-end.X)*2/3,end.Y+(n[1]-end.Y)*2/3),end);current=end;
                } else throw new InvalidDataException("SVG 路径命令不受支持");
            }
            paths[data]=path;return path;
        }
        PointF Motion(string data,double time) {
            using(var path=(GraphicsPath)PathFor(data).Clone()) {
                path.Flatten(null,.5f);var points=path.PathPoints;double total=0;
                for(int i=1;i<points.Length;i++) total+=Distance(points[i-1],points[i]);
                double target=time*total;
                for(int i=1;i<points.Length;i++) {double length=Distance(points[i-1],points[i]);if(target<=length) {double t=target/Math.Max(.001,length);return new PointF((float)(points[i-1].X+(points[i].X-points[i-1].X)*t),(float)(points[i-1].Y+(points[i].Y-points[i-1].Y)*t));}target-=length;}
                return points[points.Length-1];
            }
        }
        static double Distance(PointF a,PointF b) {return Math.Sqrt((a.X-b.X)*(a.X-b.X)+(a.Y-b.Y)*(a.Y-b.Y));}
        Brush Paint(string value,RectangleF bounds,bool dark,float opacity) {
            if(value=="none" || opacity<=0) return null;
            int alpha=(int)(Math.Min(1,opacity)*255);
            if(!value.StartsWith("url(")) return new SolidBrush(ColorOf(value,dark,alpha));
            string id=value.Substring(5,value.Length-6);var gradient=gradients[id];var stops=gradient.Elements().ToArray();
            Color a=ColorOf((string)stops[0].Attribute("stop-color"),dark,(int)(alpha*Number((string)stops[0].Attribute("stop-opacity"),1)));
            Color b=ColorOf((string)stops[stops.Length-1].Attribute("stop-color"),dark,(int)(alpha*Number((string)stops[stops.Length-1].Attribute("stop-opacity"),1)));
            if(bounds.Width<.01f) bounds.Width=1;if(bounds.Height<.01f) bounds.Height=1;
            if(gradient.Name.LocalName=="radialGradient") using(var path=new GraphicsPath()) {
                path.AddEllipse(bounds);return new PathGradientBrush(path) {CenterColor=a,SurroundColors=new[]{b}};
            }
            return new LinearGradientBrush(bounds,a,b,45f);
        }
        static void Transform(Graphics g,string transform) {
            foreach(Match match in Regex.Matches(transform??"",@"(translate|rotate|scale)\(([^)]+)\)")) {
                var n=Numbers(match.Groups[2].Value);
                if(match.Groups[1].Value=="translate") g.TranslateTransform(n[0],n.Length>1?n[1]:0);
                else if(match.Groups[1].Value=="scale") g.ScaleTransform(n[0],n.Length>1?n[1]:n[0]);
                else {if(n.Length>2)g.TranslateTransform(n[1],n[2]);g.RotateTransform(n[0]);if(n.Length>2)g.TranslateTransform(-n[1],-n[2]);}
            }
        }
        void Element(Graphics g,XElement element,double time,bool dark,string state,float inherited,string fill,string stroke,float width) {
            string tag=element.Name.LocalName,id=(string)element.Attribute("id");
            if(new[]{"defs","style","title","desc","animate","animateTransform","animateMotion"}.Contains(tag)) return;
            if(id=="success-symbol" && state!="ready" || id=="play-symbol" && state=="ready") return;
            if((string)element.Attribute("visibility")=="hidden" && id!="success-symbol") return;
            var saved=g.Save();Transform(g,(string)element.Attribute("transform"));
            foreach(var animation in element.Elements().Where(e=>e.Name.LocalName=="animateTransform")) {
                float[] values=Animated(animation,time);string type=(string)animation.Attribute("type");
                if(type=="rotate") g.RotateTransform(values[0]);else if(type=="translate") g.TranslateTransform(values[0],values.Length>1?values[1]:0);
            }
            foreach(var animation in element.Elements().Where(e=>e.Name.LocalName=="animateMotion")) {var point=Motion((string)animation.Attribute("path"),Time(animation,time));g.TranslateTransform(point.X,point.Y);}
            float opacity=inherited*Value(element,"opacity",time,1);
            fill=(string)element.Attribute("fill")??fill;stroke=(string)element.Attribute("stroke")??stroke;width=Value(element,"stroke-width",time,width);
            GraphicsPath shape=null;
            if(tag=="path") shape=(GraphicsPath)PathFor((string)element.Attribute("d")).Clone();
            else if(tag=="circle") {float r=Value(element,"r",time);shape=new GraphicsPath();shape.AddEllipse(Value(element,"cx",time)-r,Value(element,"cy",time)-r,r*2,r*2);}
            else if(tag=="rect") shape=LauncherForm.Round(new RectangleF(Value(element,"x",time),Value(element,"y",time),Value(element,"width",time),Value(element,"height",time)),Value(element,"rx",time));
            if(shape!=null) using(shape) {
                RectangleF bounds=shape.GetBounds();
                using(var brush=Paint(fill,bounds,dark,opacity*Value(element,"fill-opacity",time,1))) if(brush!=null)g.FillPath(brush,shape);
                using(var brush=Paint(stroke,bounds,dark,opacity*Value(element,"stroke-opacity",time,1))) if(brush!=null && width>0) using(var pen=new Pen(brush,width)) {
                    if((string)element.Attribute("stroke-linecap")=="round")pen.StartCap=pen.EndCap=LineCap.Round;
                    string dashes=(string)element.Attribute("stroke-dasharray");if(dashes!=null)pen.DashPattern=Numbers(dashes);
                    g.DrawPath(pen,shape);
                }
            }
            foreach(var child in element.Elements()) Element(g,child,time,dark,state,opacity,fill,stroke,width);
            g.Restore(saved);
        }
        public void Draw(Graphics g,RectangleF target,double seconds,bool dark,string state) {
            var saved=g.Save();g.SetClip(target);g.TranslateTransform(target.X,target.Y);g.ScaleTransform(target.Width/canvasWidth,target.Height/canvasHeight);
            Element(g,document.Root,seconds,dark,state,1,"#000000","none",1);g.Restore(saved);
        }
        public void Dispose() {foreach(var path in paths.Values)path.Dispose();paths.Clear();}
    }
}
