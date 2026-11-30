using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Management;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Runtime.InteropServices;
using System.Web.Script.Serialization;
using Microsoft.Win32;

namespace MiniMaxBootstrap {
    public sealed class Asset {
        public string name, sha256;
        public long size;
        public string[] urls;
    }
    public sealed class Model {
        public string path, sha256, feature;
        public long size;
        public Asset[] parts;
    }
    public sealed class CatalogAsset {
        public long size;
        public string sha256;
        public string[] urls;
        public Asset[] parts;
    }
    public sealed class ModelCatalog {
        public Dictionary<string,CatalogAsset> models;
    }
    public sealed class Manifest {
        public int schema;
        public string profile;
        public string[] defaultFeatures;
        public long supplementalBytes;
        public string version, runtimeVersion, updateChannel;
        public Dictionary<string,object> support;
        public Asset application;
        public bool applicationEmbedded;
        public Asset[] runtime;
        public Asset[] prerequisites;
        public Model[] models;
    }
    public sealed class Record {
        public string path, sha256;
        public long size, modified;
    }
    public sealed class State {
        public string version;
        public Asset applicationAsset;
        public string[] features;
        public int selectionVersion;
        public bool ready;
        public Record[] application, runtime, models;
    }
    public sealed class PublicRelease {
        public string version;
        public PublicAsset asset;
    }
    public sealed class PublicAsset {
        public string name, url, sha256;
        public long size;
    }
    public sealed class Inspection {
        public bool application, runtime;
        public List<Model> models = new List<Model>();
        public List<string> issues = new List<string>();
        public long bytes;
    }
    public static class Engine {
        public static readonly string[] AllFeatures={"h3","reference","image","clone","background"};
        [DllImport("kernel32.dll")] static extern uint SetThreadExecutionState(uint flags);
        public static readonly JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 };
        public static Action<string> Log = delegate {};
        public static Action<long,long> Progress = delegate {};
        public static string Hash(string path, CancellationToken token) {
            using(var stream = File.OpenRead(path)) using(var hash = SHA256.Create()) {
                var buffer = new byte[4 * 1024 * 1024];
                int n;
                while((n = stream.Read(buffer,0,buffer.Length)) > 0) {
                    token.ThrowIfCancellationRequested(); hash.TransformBlock(buffer,0,n,null,0);
                }
                hash.TransformFinalBlock(new byte[0],0,0);
                return BitConverter.ToString(hash.Hash).Replace("-","").ToLowerInvariant();
            }
        }
        public static bool Matches(string path, long size, string hash, CancellationToken token) {
            return File.Exists(path) && new FileInfo(path).Length == size && Hash(path,token) == hash;
        }
        public static bool Present(string path,long size) {return File.Exists(path) && new FileInfo(path).Length==size;}
        public static string Safe(string root, string relative) {
            root = Path.GetFullPath(root).TrimEnd(Path.DirectorySeparatorChar);
            if(String.IsNullOrWhiteSpace(relative) || relative.Contains(":") || relative.Contains("\\") || relative.StartsWith("/") ||
               relative.Split('/').Any(p => p == ".." || p == "." || p.Length == 0 || p.EndsWith(".") || p.EndsWith(" ")))
                throw new IOException("清单路径无效：" + relative);
            string path = Path.GetFullPath(Path.Combine(root,relative.Replace('/',Path.DirectorySeparatorChar)));
            if(!path.StartsWith(root + Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)) throw new IOException("路径超出安装目录");
            for(string current = path; current != null; current = Path.GetDirectoryName(current)) {
                if((File.Exists(current) || Directory.Exists(current)) && (File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("安装目录不能经过符号链接或目录连接：" + current);
                if(String.Equals(current,root,StringComparison.OrdinalIgnoreCase)) break;
            }
            return path;
        }
        static void ValidateHash(long size, string hash) {
            if(size <= 0 || !Regex.IsMatch(hash ?? "", "^[a-f0-9]{64}$")) throw new IOException("清单大小或 SHA-256 无效");
        }
        static void ValidateAsset(Asset asset, bool microsoft = false) {
            if(asset == null) throw new IOException("资源清单缺失");
            ValidateHash(asset.size,asset.sha256);
            if(String.IsNullOrWhiteSpace(asset.name) || Path.GetFileName(asset.name) != asset.name || asset.name.Contains(":") || asset.name.Contains("/")) throw new IOException("资源名称无效");
            if(asset.urls == null || asset.urls.Length == 0) throw new IOException("清单缺少下载源");
            foreach(string url in asset.urls) {
                Uri uri;
                if(!Uri.TryCreate(url,UriKind.Absolute,out uri) || uri.Scheme != "https" || !String.IsNullOrEmpty(uri.UserInfo) ||
                   !(uri.Host == "modelscope.cn" || uri.Host == "hf-mirror.com" || (microsoft && uri.Host.EndsWith(".microsoft.com",StringComparison.OrdinalIgnoreCase)))) throw new IOException("下载源不在可信 HTTPS 域名范围内");
            }
        }
        public static void Validate(Manifest manifest) {
            Version version;
            if(manifest == null || (manifest.schema != 1 && manifest.schema != 2) || !Version.TryParse(manifest.version,out version)) throw new IOException("启动器清单版本无效");
            if(manifest.schema==2 && (manifest.profile!="complete-local-v1" || manifest.defaultFeatures==null || !AllFeatures.OrderBy(x=>x).SequenceEqual(manifest.defaultFeatures.OrderBy(x=>x)))) throw new IOException("完整安装功能清单缺失");
            ValidateAsset(manifest.application);
            if(manifest.prerequisites == null || !manifest.prerequisites.Select(a=>a.name).OrderBy(x=>x).SequenceEqual(new[]{"MicrosoftEdgeWebview2Setup.exe","VC_redist.x64.exe"}.OrderBy(x=>x)))
                throw new IOException("系统运行库清单不完整");
            foreach(var a in manifest.prerequisites) ValidateAsset(a,true);
            if(manifest.runtime == null || manifest.runtime.Length != 4 || manifest.runtime.Select(a=>a.name).Distinct(StringComparer.OrdinalIgnoreCase).Count() != 4)
                throw new IOException("完整运行时分卷缺失");
            string runtimeBase = "MiniMax-H3-" + manifest.runtimeVersion + "-Runtime-Setup";
            var expected = new[] { runtimeBase + ".exe",runtimeBase + "-1.bin",runtimeBase + "-2.bin",runtimeBase + "-3.bin" };
            if(!expected.OrderBy(x=>x).SequenceEqual(manifest.runtime.Select(a=>a.name).OrderBy(x=>x))) throw new IOException("运行时分卷名称不匹配");
            foreach(var a in manifest.runtime) ValidateAsset(a);
            var paths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach(var model in manifest.models ?? new Model[0]) {
                Safe(Path.GetTempPath(),model.path);
                if(!(model.path.StartsWith("vendor/ComfyUI/models/") || (model.feature=="clone" && model.path.StartsWith("models/clone/"))) || !paths.Add(model.path) || !AllFeatures.Contains(model.feature)) throw new IOException("模型清单路径或功能无效");
                ValidateHash(model.size,model.sha256);
                if(model.parts == null || model.parts.Length == 0 || model.parts.Sum(a=>a.size) != model.size) throw new IOException("模型分卷不完整");
                foreach(var a in model.parts) ValidateAsset(a);
            }
        }
        public static Manifest Embedded() {
            using(var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("launcher.json"))
            using(var reader = new StreamReader(stream,Encoding.UTF8)) {
                var manifest = Json.Deserialize<Manifest>(reader.ReadToEnd()); Validate(manifest); return manifest;
            }
        }
        public static State ReadState(string root) {
            string path = Safe(root,"outputs/launcher/state.json");
            if(!File.Exists(path)) return new State();
            try { return Json.Deserialize<State>(File.ReadAllText(path,Encoding.UTF8)) ?? new State(); }
            catch { Log("上次维护记录无法读取，将重新检查。"); return new State(); }
        }
        public static void Replace(string temporary, string target) {
            if(File.Exists(target)) File.Replace(temporary,target,null);
            else File.Move(temporary,target);
        }
        public static void WriteJson(string path, object data) {
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            string part = path + ".new";
            File.WriteAllText(part,Json.Serialize(data),new UTF8Encoding(false)); Replace(part,path);
        }
        public static FileStream Lock(string root) {
            string path = Safe(root,"outputs/launcher/maintenance.lock");
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            try { return new FileStream(path,FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None); }
            catch(IOException) { throw new IOException("另一个安装／修复会话正在操作此目录，请等待完成。"); }
        }
        public static void Guard(string root, Manifest manifest) {
            if(Directory.Exists(Path.Combine(root,".git")) || String.Equals(Path.GetPathRoot(root).TrimEnd('\\'),root.TrimEnd('\\'),StringComparison.OrdinalIgnoreCase))
                throw new IOException("请选择独立安装目录，不能覆盖源码仓库或磁盘根目录。");
            foreach(string folder in new[]{"app","web","scripts","runtime/python","runtime/ffmpeg","vendor/ComfyUI","comfy_extensions","tools/clone_depth","tools/image_background","third_party/qwen-image21","third_party/h3-fun-control","third_party/video-depth-anything"}) {
                string scoped=Safe(root,folder);
                if(Directory.Exists(scoped)) foreach(string file in Enumerate(scoped)) Safe(root,file.Substring(root.TrimEnd('\\').Length+1).Replace('\\','/'));
            }
            string exe = Safe(root,"MiniMax-H3-Workbench.exe");
            Version wanted = new Version(manifest.version), installed;
            if(File.Exists(exe) && Version.TryParse(FileVersionInfo.GetVersionInfo(exe).ProductVersion,out installed) && installed > wanted)
                throw new IOException("已安装工作台高于此启动器版本，请使用新版启动器，避免降级。");
            using(var search = new ManagementObjectSearcher("SELECT ExecutablePath, ProcessId FROM Win32_Process"))
            using(var processes = search.Get()) foreach(ManagementObject process in processes) {
                string path = process["ExecutablePath"] as string;
                if(String.IsNullOrEmpty(path) || Convert.ToInt32(process["ProcessId"]) == Process.GetCurrentProcess().Id) continue;
                if(path.StartsWith(Path.GetFullPath(root).TrimEnd('\\') + "\\",StringComparison.OrdinalIgnoreCase) &&
                   !String.Equals(path,Assembly.GetExecutingAssembly().Location,StringComparison.OrdinalIgnoreCase))
                    throw new IOException("目标目录仍有程序运行，请先退出工作台及本地服务后再维护：" + Path.GetFileName(path));
            }
        }
        static void AdoptApplication(Manifest manifest,string version,Asset asset) {
            ValidateAsset(asset);
            string expected="https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/releases/"+version+"/"+asset.name;
            if(asset.name!="MiniMax-H3-Workbench-Setup-"+version+".exe" || asset.urls.Length!=1 || asset.urls[0]!=expected)
                throw new IOException("新版工作台的固定发行路径无效");
            manifest.version=version;manifest.application=asset;manifest.applicationEmbedded=false;
        }
        public static void ResolveNewerApplication(string root,Manifest manifest,CancellationToken token,bool checkForUpdates=true) {
            var state=ReadState(root);Version known;
            if(Version.TryParse(state.version,out known) && known>new Version(manifest.version) && state.applicationAsset!=null)
                AdoptApplication(manifest,state.version,state.applicationAsset);
            string executable=Safe(root,"MiniMax-H3-Workbench.exe");Version installed;
            Version.TryParse(File.Exists(executable)?FileVersionInfo.GetVersionInfo(executable).ProductVersion:null,out installed);
            if(!checkForUpdates && installed!=null && installed<=new Version(manifest.version))return;
            if(String.IsNullOrEmpty(manifest.updateChannel) && (installed==null || installed<=new Version(manifest.version))) return;
            Log("正在获取最新公开工作台版本");
            string channel=manifest.updateChannel ?? "https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/latest.json";
            var request=(HttpWebRequest)WebRequest.Create(channel+(channel.Contains("?")?"&":"?")+"launcher="+DateTime.UtcNow.Ticks);
            request.Timeout=30000;request.ReadWriteTimeout=30000;
            request.CachePolicy=new System.Net.Cache.RequestCachePolicy(System.Net.Cache.RequestCacheLevel.NoCacheNoStore);
            token.ThrowIfCancellationRequested();
            using(token.Register(request.Abort)) try {
            using(var response=request.GetResponse()) using(var reader=new StreamReader(response.GetResponseStream(),Encoding.UTF8)) {
                char[] buffer=new char[1024*1024];int count=reader.ReadBlock(buffer,0,buffer.Length);
                if(count==buffer.Length) throw new IOException("更新清单过大");
                var release=Json.Deserialize<PublicRelease>(new string(buffer,0,count));
                if(release==null || !Version.TryParse(release.version,out known) || (installed!=null && known<installed) || release.asset==null)
                    throw new IOException("官方更新清单尚未包含已安装版本，禁止降级修复");
                AdoptApplication(manifest,release.version,new Asset {name=release.asset.name,size=release.asset.size,sha256=release.asset.sha256,urls=new[]{release.asset.url}});
                Log("最新公开版本："+manifest.version);
            }
            } catch(WebException) {token.ThrowIfCancellationRequested();throw;}
        }
        public static void RefreshModelCatalog(string root,Manifest manifest) {
            if(String.IsNullOrEmpty(manifest.updateChannel))return;
            var models=new List<Model>(manifest.models);
            string[] catalogs={"h3-models.json","qwen21-models.json","clone-models.json"};
            string[] features={"h3","image","clone"};
            for(int i=0;i<catalogs.Length;i++) {
                string path=Safe(root,"scripts/"+catalogs[i]);
                if(!File.Exists(path))continue;
                var catalog=Json.Deserialize<ModelCatalog>(File.ReadAllText(path,Encoding.UTF8));
                string feature=features[i];
                models.RemoveAll(m=>feature=="clone"?m.path.StartsWith("models/clone/"):m.feature==feature || (feature=="h3" && m.feature=="reference"));
                foreach(var entry in catalog.models) {
                    var spec=entry.Value;
                    var parts=spec.parts ?? new[]{new Asset {name=Path.GetFileName(entry.Key),size=spec.size,sha256=spec.sha256,urls=spec.urls}};
                    models.Add(new Model {path=(feature=="clone"?"models/clone/":"vendor/ComfyUI/models/")+entry.Key,
                        feature=feature=="h3" && entry.Key.Contains("ref2va")?"reference":feature,size=spec.size,sha256=spec.sha256,parts=parts});
                }
            }
            manifest.models=models.ToArray();
        }
        static bool Unchanged(string path, Record record) {
            return File.Exists(path) && new FileInfo(path).Length==record.size && record.modified>0 && File.GetLastWriteTimeUtc(path).Ticks==record.modified;
        }
        static bool RecordsMatch(string root, Record[] records, CancellationToken token, bool fast=false) {
            if(records == null || records.Length == 0) return false;
            foreach(var file in records) {
                token.ThrowIfCancellationRequested();
                string path=Safe(root,file.path);
                if(fast ? !Present(path,file.size) : !Matches(path,file.size,file.sha256,token)) { Log("缺失或不完整：" + file.path); return false; }
            }
            return true;
        }
        static string Helper(string cache,Manifest manifest) {
            string target = Path.Combine(cache,"repair_environment.py");
            using(var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("repair_environment.py"))
            using(var output = File.Create(target)) stream.CopyTo(output);
            WriteJson(Path.Combine(cache,"resources.json"),manifest);
            return target;
        }
        public static int Run(string exe, string arguments, string root, CancellationToken token, bool capture) {
            var info = new ProcessStartInfo(exe,arguments) { WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,
                RedirectStandardOutput=capture,RedirectStandardError=capture };
            if(capture) {info.StandardOutputEncoding=Encoding.UTF8;info.StandardErrorEncoding=Encoding.UTF8;}
            info.EnvironmentVariables.Remove("PYTHONHOME"); info.EnvironmentVariables.Remove("PYTHONPATH");
            info.EnvironmentVariables["PYTHONNOUSERSITE"]="1"; info.EnvironmentVariables["PYTHONUTF8"]="1";
            info.EnvironmentVariables["PATH"]=Path.Combine(root,"runtime/ffmpeg") + ";" + info.EnvironmentVariables["PATH"];
            using(var process = Process.Start(info)) {
                if(capture) {
                    process.OutputDataReceived += (s,e)=> { if(e.Data != null) Log(e.Data); };
                    process.ErrorDataReceived += (s,e)=> { if(e.Data != null) Log(e.Data); };
                    process.BeginOutputReadLine(); process.BeginErrorReadLine();
                }
                // Inno 安装阶段必须完成事务；暂停仅在它退出后生效。
                while(!process.WaitForExit(200)) {
                    if(capture && token.IsCancellationRequested) { process.Kill(); process.WaitForExit(); token.ThrowIfCancellationRequested(); }
                }
                process.WaitForExit(); return process.ExitCode;
            }
        }
        static string Quote(string value) { if(value.Contains("\"")) throw new IOException("路径不能包含引号"); return "\"" + value + "\""; }
        static bool Probe(string root, string cache, Manifest manifest,string operation, string[] features, CancellationToken token) {
            string python = Safe(root,"runtime/python/python.exe");
            if(!File.Exists(python)) return false;
            try {return Run(python,"-I -X utf8 " + Quote(Helper(cache,manifest)) + " " + Quote(root) + " " + operation + " " + Quote(String.Join(",",features)),root,token,true) == 0;}
            catch(System.ComponentModel.Win32Exception error) {Log("Python 启动失败，需要修复运行时："+error.Message);return false;}
        }
        public static Inspection Inspect(string root, string cache, Manifest manifest, string[] features, CancellationToken token, bool fast=true) {
            var result = new Inspection(); var state = ReadState(root);
            Log("正在检查工作台程序文件");
            result.application = state.version != manifest.version || !RecordsMatch(root,state.application,token,fast);
            if(result.application) { result.bytes += manifest.application.size; result.issues.Add("工作台程序需要安装或修复"); }
            if(features.Length > 0) {
                Log("正在检查 Python、媒体工具及关键模块");
                bool probe = Probe(root,cache,manifest,"probe",features,token);
                result.runtime = !probe || (state.runtime != null && !RecordsMatch(root,state.runtime,token,fast));
                if(result.runtime) { result.bytes += manifest.runtime.Sum(a=>a.size); result.issues.Add("本地基础运行时需要补齐或修复"); }
                if(probe && !result.application && !Probe(root,cache,manifest,"check",features,token)) result.issues.Add("生成后端／节点依赖需要补齐或设备未就绪");
            }
            foreach(var model in manifest.models.Where(m=>features.Contains(m.feature))) {
                Log("正在检查模型是否齐全：" + Path.GetFileName(model.path));
                string target=Safe(root,model.path);
                var known=(state.models ?? new Record[0]).FirstOrDefault(r=>r.path==model.path && r.size==model.size && r.sha256==model.sha256);
                if(fast ? !Present(target,model.size) : !Matches(target,model.size,model.sha256,token)) {
                    result.models.Add(model); result.bytes += model.size;
                    result.issues.Add("模型需要补齐或修复：" + Path.GetFileName(model.path));
                }
            }
            return result;
        }
        public static string Download(string cache, Asset asset, CancellationToken token) {
            string target = Safe(cache,asset.sha256 + "/" + asset.name);
            Directory.CreateDirectory(Path.GetDirectoryName(target));
            if(Present(target,asset.size)) { Log("复用已下载的缓存：" + asset.name); return target; }
            string part = target + ".part";
            Exception last = null;
            foreach(string url in asset.urls) for(int attempt=0;attempt<2;attempt++) {
                token.ThrowIfCancellationRequested();
                try {
                    if(File.Exists(part) && new FileInfo(part).Length >= asset.size) {
                        if(Matches(part,asset.size,asset.sha256,token)) { Replace(part,target); return target; }
                        File.Delete(part);
                    }
                    long offset = File.Exists(part) ? new FileInfo(part).Length : 0;
                    using(var digest=SHA256.Create()) {
                    var prefix=new byte[4*1024*1024];
                    if(offset>0)using(var previous=File.OpenRead(part)) {int n;while((n=previous.Read(prefix,0,prefix.Length))>0) {token.ThrowIfCancellationRequested();digest.TransformBlock(prefix,0,n,null,0);}}
                    Log("下载 " + asset.name + " · " + new Uri(url).Host + (offset>0 ? "（断点续传）" : ""));
                    var request=(HttpWebRequest)WebRequest.Create(url);
                    if(attempt>0) request.Proxy=null;
                    request.UserAgent="MiniMax-H3-Launcher/1"; request.Timeout=30000; request.ReadWriteTimeout=30000;
                    request.AutomaticDecompression=DecompressionMethods.None;
                    if(offset>0) request.AddRange(offset);
                    using(token.Register(()=>request.Abort()))
                    using(var response=(HttpWebResponse)request.GetResponse()) {
                        if(response.StatusCode == HttpStatusCode.PartialContent || response.Headers["Content-Range"]!=null) {
                            var range=Regex.Match(response.Headers["Content-Range"] ?? "",@"^bytes (\d+)-(\d+)/(\d+)$");
                            if(!range.Success || Int64.Parse(range.Groups[1].Value)!=offset || Int64.Parse(range.Groups[3].Value)!=asset.size ||
                               Int64.Parse(range.Groups[2].Value)<offset || Int64.Parse(range.Groups[2].Value)>=asset.size) throw new IOException("服务器续传范围与清单不匹配");
                        } else if(response.StatusCode==HttpStatusCode.OK) {offset=0;digest.Initialize();}
                        else throw new IOException("下载响应异常：" + response.StatusCode);
                        using(var output=new FileStream(part,offset>0?FileMode.Append:FileMode.Create,FileAccess.Write,FileShare.Read))
                        using(var input=response.GetResponseStream()) {
                            var buffer=new byte[1024*1024]; int n;
                            while((n=input.Read(buffer,0,buffer.Length))>0) {
                                token.ThrowIfCancellationRequested(); offset+=n;
                                if(offset>asset.size) throw new IOException("下载内容超过清单大小");
                                output.Write(buffer,0,n); digest.TransformBlock(buffer,0,n,null,0); Progress(offset,asset.size);
                            }
                            output.Flush(true);
                        }
                    }
                    digest.TransformFinalBlock(new byte[0],0,0);
                    if(offset!=asset.size || BitConverter.ToString(digest.Hash).Replace("-","").ToLowerInvariant()!=asset.sha256) throw new IOException("下载大小或 SHA-256 不符");
                    Replace(part,target); return target;
                    }
                } catch(OperationCanceledException) { throw; }
                  catch(Exception error) { token.ThrowIfCancellationRequested(); last=error; Log("下载源失败，将重试／切换：" + error.Message); }
            }
            throw new IOException("全部下载源失败，已保留断点：" + asset.name,last);
        }
        public static void InstallModel(string root,string cache,Model model,CancellationToken token) {
            string target=Safe(root,model.path); Directory.CreateDirectory(Path.GetDirectoryName(target));
            if(Present(target,model.size))return;
            string[] parts=model.parts.Select(a=>Download(cache,a,token)).ToArray();
            if(model.parts.Length==1 && model.parts[0].size==model.size && model.parts[0].sha256==model.sha256) {Replace(parts[0],target);return;}
            string temporary=target+".launcher-installing";
            using(var digest=SHA256.Create())
            using(var output=new FileStream(temporary,FileMode.Create,FileAccess.Write)) {
                var buffer=new byte[4*1024*1024];
                foreach(string part in parts) using(var input=File.OpenRead(part)) {
                    int n; while((n=input.Read(buffer,0,buffer.Length))>0) { token.ThrowIfCancellationRequested(); output.Write(buffer,0,n);digest.TransformBlock(buffer,0,n,null,0); }
                }
                output.Flush(true);
                digest.TransformFinalBlock(new byte[0],0,0);
                if(output.Length!=model.size || BitConverter.ToString(digest.Hash).Replace("-","").ToLowerInvariant()!=model.sha256) throw new IOException("模型合并校验失败，原文件保留："+model.path);
            }
            Replace(temporary,target);
            // 完整模型落盘后删除本次已验证的分卷，避免同时占用两份数十 GB 权重。
            foreach(string part in parts) File.Delete(part);
        }
        static string ApplicationPackage(string cache,Manifest manifest,CancellationToken token) {
            if(!manifest.applicationEmbedded)return Download(cache,manifest.application,token);
            string target=Safe(cache,manifest.application.sha256+"/"+manifest.application.name);
            if(Present(target,manifest.application.size))return target;
            Directory.CreateDirectory(Path.GetDirectoryName(target));
            using(var input=Assembly.GetExecutingAssembly().GetManifestResourceStream("application.exe")) {
                if(input==null)throw new IOException("内嵌应用安装包缺失");
                using(var output=File.Create(target+".part"))using(var hash=SHA256.Create()) {
                    var buffer=new byte[1024*1024];int n;long size=0;
                    while((n=input.Read(buffer,0,buffer.Length))>0) {token.ThrowIfCancellationRequested();output.Write(buffer,0,n);hash.TransformBlock(buffer,0,n,null,0);size+=n;}
                    hash.TransformFinalBlock(new byte[0],0,0);
                    if(size!=manifest.application.size || BitConverter.ToString(hash.Hash).Replace("-","").ToLowerInvariant()!=manifest.application.sha256)throw new IOException("内嵌应用包与构建凭据不匹配");
                }
            }
            Replace(target+".part",target);return target;
        }
        static void Install(string file,string root,string cache,CancellationToken token) {
            Log("正在运行经过校验的安装包；本阶段完成后可暂停。");
            int code=Run(file,"/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /CLOSEAPPLICATIONS=0 /DIR=" + Quote(root) + " /LOG=" + Quote(Path.Combine(cache,"inno-"+Path.GetFileName(file)+".log")),root,token,false);
            if(code!=0) throw new IOException("安装未成功，退出码 " + code + "，请查看 Inno 安装日志。");
            token.ThrowIfCancellationRequested();
        }
        static Record[] Snapshot(string root,IEnumerable<string> folders,CancellationToken token) {
            var records=new List<Record>();
            foreach(string folder in folders) {
                string path=Safe(root,folder);
                IEnumerable<string> files=File.Exists(path)?new[]{path}:Directory.Exists(path)?Enumerate(path,folder=="vendor/ComfyUI"):new string[0];
                foreach(string file in files) {
                    string relative=file.Substring(root.TrimEnd('\\').Length+1).Replace('\\','/');
                    Safe(root,relative);
                    if(file.EndsWith(".pyc") || file.Contains("\\__pycache__\\")) continue;
                    records.Add(new Record {path=relative,size=new FileInfo(file).Length,modified=File.GetLastWriteTimeUtc(file).Ticks});
                }
            }
            return records.ToArray();
        }
        static IEnumerable<string> Enumerate(string directory,bool comfyRoot=false,bool comfyCustom=false) {
            foreach(string file in Directory.GetFiles(directory)) yield return file;
            foreach(string child in Directory.GetDirectories(directory)) {
                string name=Path.GetFileName(child);
                if(name=="__pycache__" || name==".git" || (comfyRoot && new[]{"models","input","output","user","temp"}.Contains(name))) continue;
                if(comfyCustom && new[]{"H3-Optimizations","minimax_clone_depth_control","minimax_canvas_loader","h3_generation_diagnostics","minimax_unbounded_scheduler","ComfyUI-GGUF"}.Contains(name)) continue;
                if((File.GetAttributes(child)&FileAttributes.ReparsePoint)!=0) throw new IOException("运行时索引遇到目录连接："+child);
                foreach(string file in Enumerate(child,false,comfyRoot && name=="custom_nodes")) yield return file;
            }
        }
        static bool PrerequisiteInstalled(string name) {
            using(var machine=RegistryKey.OpenBaseKey(RegistryHive.LocalMachine,RegistryView.Registry64)) {
                if(name=="VC_redist.x64.exe") using(var key=machine.OpenSubKey(@"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"))
                    return key!=null && Convert.ToInt32(key.GetValue("Installed",0))==1 && Convert.ToInt32(key.GetValue("Minor",0))>=44;
            }
            if(name=="MicrosoftEdgeWebview2Setup.exe") foreach(var hive in new[]{RegistryHive.LocalMachine,RegistryHive.CurrentUser})
                foreach(var view in new[]{RegistryView.Registry32,RegistryView.Registry64})
                    using(var registry=RegistryKey.OpenBaseKey(hive,view))
                    using(var key=registry.OpenSubKey(@"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}")) {
                        string version=key==null?null:key.GetValue("pv") as string;
                        if(!String.IsNullOrEmpty(version) && version!="0.0.0.0") return true;
                    }
            return false;
        }
        static void PreparePrerequisites(string root,string cache,Manifest manifest,CancellationToken token) {
            foreach(var asset in manifest.prerequisites ?? new Asset[0]) {
                if(PrerequisiteInstalled(asset.name)) {Log("系统运行库已安装："+asset.name);continue;}
                string file=Download(cache,asset,token);
                string escaped=file.Replace("'","''");
                string command="$s=Get-AuthenticodeSignature -LiteralPath '"+escaped+"'; if($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch 'Microsoft Corporation'){exit 1}";
                string powershell=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),@"WindowsPowerShell\v1.0\powershell.exe");
                if(Run(powershell,"-NoProfile -NonInteractive -Command \""+command+"\"",root,token,true)!=0) throw new IOException("Microsoft 系统安装程序签名无效");
                int code=Run(file,asset.name=="VC_redist.x64.exe"?"/install /quiet /norestart":"/silent /install",root,token,false);
                if(code==3010)Log("系统运行库建议重启；继续执行真实环境自检，当前环境可用时正常完成。");
                if((code!=0 && code!=1638 && code!=3010) || !PrerequisiteInstalled(asset.name)) throw new IOException("系统运行库安装未通过，退出码："+code);
            }
        }
        static bool ReceiptMatches(string path,string[] features,Manifest manifest) {
            try {
                if(!File.Exists(path))return false;
                var receipt=Json.Deserialize<Dictionary<string,object>>(File.ReadAllText(path,Encoding.UTF8));
                var verified=receipt.ContainsKey("features")?receipt["features"] as System.Collections.IEnumerable:null;
                return receipt.ContainsKey("ready") && Convert.ToBoolean(receipt["ready"]) && verified!=null && !(receipt["features"] is string)
                    && features.OrderBy(x=>x).SequenceEqual(verified.Cast<object>().Select(x=>x as string).OrderBy(x=>x))
                    && (manifest.schema!=2 || (receipt.ContainsKey("profile") && Convert.ToString(receipt["profile"])==manifest.profile));
            } catch(IOException) {return false;} catch(ArgumentException) {return false;} catch(InvalidOperationException) {return false;}
        }
        public static void Maintain(string root,string cache,Manifest manifest,string[] features,bool launch,bool forceRuntime,CancellationToken token) {
            root=Path.GetFullPath(root).TrimEnd('\\'); Directory.CreateDirectory(root); Directory.CreateDirectory(cache);
            using(Lock(root)) {
              SetThreadExecutionState(0x80000001);
              try {
                ResolveNewerApplication(root,manifest,token,!launch || !File.Exists(Safe(root,"MiniMax-H3-Workbench.exe")));
                RefreshModelCatalog(root,manifest);
                Guard(root,manifest);
                string readyReceipt=Safe(root,"outputs/launcher/readiness.json");
                var plan=Inspect(root,cache,manifest,features,token,true);
                var state=ReadState(root);
                bool reuseReadiness=state.ready && !forceRuntime && plan.issues.Count==0 && ReceiptMatches(readyReceipt,features,manifest);
                if(!reuseReadiness && File.Exists(readyReceipt))File.Delete(readyReceipt);
                bool runtime=(plan.runtime || forceRuntime) && features.Length>0;
                long needed=plan.bytes + (runtime?12L*1024*1024*1024:0) + (plan.models.Count>0?plan.models.Max(m=>m.size):0) + (features.Length>0?manifest.supplementalBytes:0);
                if(new DriveInfo(Path.GetPathRoot(root)).AvailableFreeSpace<needed) throw new IOException("磁盘空间不足，需预留约 " + (needed/1073741824.0).ToString("F1") + " GiB（含下载和安装临时空间）。");
                if(runtime) {
                    // Inno 分卷必须位于同一目录；固定目录支持安装中断后恢复。
                    string session=Safe(cache,"runtime-"+manifest.runtimeVersion); Directory.CreateDirectory(session);
                    foreach(var asset in manifest.runtime) {
                        string downloaded=Download(cache,asset,token),dest=Safe(session,asset.name);
                        if(!File.Exists(dest)) File.Copy(downloaded,dest);
                        if(!Present(dest,asset.size)) { File.Delete(dest); File.Copy(downloaded,dest); }
                    }
                    Guard(root,manifest); Install(Safe(session,manifest.runtime.First(a=>a.name.EndsWith(".exe")).name),root,cache,token);
                    if(!Probe(root,cache,manifest,"probe",features,token)) throw new IOException("基础运行时安装后检查未通过，停止启动，请查看日志。");
                    Log("正在记录运行环境文件");
                    // 基础包包含旧应用脚本，必须在成功／中断恢复时强制恢复当前工作台。
                    plan.application=true;
                }
                PreparePrerequisites(root,cache,manifest,token);
                if(plan.application) {
                    string package=ApplicationPackage(cache,manifest,token);
                    Guard(root,manifest); Install(package,root,cache,token);
                    state.application=Snapshot(root,new[]{"MiniMax-H3-Workbench.exe","app","web","scripts","comfy_extensions","tools/clone_depth","tools/image_background","third_party/qwen-image21","third_party/h3-fun-control","third_party/video-depth-anything"},token);
                }
                RefreshModelCatalog(root,manifest);
                plan.models=manifest.models.Where(m=>features.Contains(m.feature) && !Present(Safe(root,m.path),m.size)).ToList();
                if(features.Length>0 && !reuseReadiness && !Probe(root,cache,manifest,"prepare",features,token)) throw new IOException("生成依赖或硬件检查未通过，停止安装模型；修复日志已保留。");
                foreach(var model in plan.models) InstallModel(root,cache,model,token);
                if(features.Length>0 && !reuseReadiness && !Probe(root,cache,manifest,"repair",features,token)) throw new IOException("辅助资源补齐失败，安装未完成；下载断点已保留。");
                foreach(var model in manifest.models.Where(m=>features.Contains(m.feature)))
                    if(!Present(Safe(root,model.path),model.size))throw new IOException("模型尚未下载完整："+model.path);
                if(features.Length>0 && !reuseReadiness)
                    WriteJson(readyReceipt,new {ready=true,features=features,profile=manifest.profile,mode="environment-and-download"});
                if(features.Length>0) {
                    if(!ReceiptMatches(readyReceipt,features,manifest))throw new IOException("缺少完整且匹配的生成环境验收凭据，不能标记安装完成。");
                }
                if(features.Length>0 && (runtime || state.runtime==null || plan.application)) state.runtime=Snapshot(root,new[]{"runtime/python","runtime/ffmpeg","vendor/ComfyUI"},token);
                state.models=manifest.models.Where(m=>features.Contains(m.feature)).Select(m=>new Record {path=m.path,size=m.size,sha256=m.sha256,modified=File.GetLastWriteTimeUtc(Safe(root,m.path)).Ticks}).ToArray();
                if(!File.Exists(Safe(root,"MiniMax-H3-Workbench.exe"))) throw new IOException("工作台主程序缺失，未完成安装。");
                state.version=manifest.version; state.features=features;state.applicationAsset=manifest.application;state.selectionVersion=2;state.ready=true;
                WriteJson(Safe(root,"outputs/launcher/state.json"),state);
                string installedLauncher=Safe(root,"MiniMax-H3-Launcher.exe");
                string self=Assembly.GetExecutingAssembly().Location;
                if(!String.Equals(self,installedLauncher,StringComparison.OrdinalIgnoreCase)) {
                    File.Copy(self,installedLauncher+".new",true); Replace(installedLauncher+".new",installedLauncher);
                }
                Program.CreateShortcuts(root);
                string runtimeSession=Safe(cache,"runtime-"+manifest.runtimeVersion);
                if(Directory.Exists(runtimeSession)) foreach(var asset in manifest.runtime) {
                    string duplicate=Safe(runtimeSession,asset.name);
                    if(File.Exists(duplicate)) File.Delete(duplicate);
                }
                Log("环境检查与模型下载完成，可以开始创作。");
                if(launch) Process.Start(new ProcessStartInfo(Safe(root,"MiniMax-H3-Workbench.exe")) {WorkingDirectory=root,UseShellExecute=true});
              } finally {SetThreadExecutionState(0x80000000);}
            }
        }
    }
}
