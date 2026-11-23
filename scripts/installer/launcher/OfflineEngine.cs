using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using Microsoft.Win32;

namespace MiniMaxBootstrap {
    public sealed class Asset { public string name,sha256; public long size,offset; }
    public sealed class Model { public string path,sha256,feature; public long size; public Asset[] parts; }
    public sealed class ManagedFile { public string path,sha256; public long size; public bool model,application; }
    public sealed class Manifest {
        public int schema; public string version,profile,application_version,dependency_version,source_commit,vc_sha256;
        public long supplementalBytes,runtimeBytes,applicationBytes; public Model[] models; public Model runtimeArchive,applicationArchive,webviewArchive;
        public ManagedFile[] files,applicationFiles; public Asset[] volumes;
        public EnvironmentSpec environment;
    }
    public sealed class State { public int selectionVersion; public string[] features; public bool ready; }
    public sealed class Inspection {
        public bool runtime,application,system; public long bytes; public List<Model> models=new List<Model>(); public List<string> issues=new List<string>();
        public List<ManagedFile> runtimeFiles=new List<ManagedFile>(),applicationFiles=new List<ManagedFile>();
    }
    public sealed class EnvironmentSpec {public string torch,cuda;}
    public sealed class EnvironmentProbe {public string[] repair_prefixes;public string hardware_error;}
    // The same seekable reader serves models and ZIP64 runtime archives spread
    // across 2 GB media files. No joined archive or second model copy is needed.
    public sealed class VolumeStream:Stream {
        readonly string directory; readonly Asset[] parts; readonly long length;
        FileStream current; int opened=-1; long position;
        public VolumeStream(string directory,Asset[] parts) {this.directory=directory;this.parts=parts;length=parts.Sum(p=>p.size);}
        public override bool CanRead {get{return true;}} public override bool CanSeek {get{return true;}} public override bool CanWrite {get{return false;}}
        public override long Length {get{return length;}} public override long Position {get{return position;}set{Seek(value,SeekOrigin.Begin);}}
        public override long Seek(long offset,SeekOrigin origin) {
            long next=origin==SeekOrigin.Begin?offset:origin==SeekOrigin.Current?position+offset:length+offset;
            if(next<0 || next>length)throw new IOException("离线分卷读取位置无效");return position=next;
        }
        public override int Read(byte[] buffer,int offset,int count) {
            if(position>=length || count==0)return 0;
            long begin=0;int index=0;for(;index<parts.Length;index++) {if(position<begin+parts[index].size)break;begin+=parts[index].size;}
            if(index>=parts.Length)return 0;
            if(index!=opened) {if(current!=null)current.Dispose();current=File.OpenRead(Engine.Safe(directory,parts[index].name));opened=index;}
            current.Position=parts[index].offset+position-begin;
            int amount=(int)Math.Min(count,begin+parts[index].size-position);
            int read=current.Read(buffer,offset,amount);if(read==0)throw new IOException("离线分卷不完整："+parts[index].name);position+=read;return read;
        }
        public override void Flush(){} public override void SetLength(long value){throw new NotSupportedException();}
        public override void Write(byte[] buffer,int offset,int count){throw new NotSupportedException();}
        protected override void Dispose(bool disposing){if(disposing && current!=null)current.Dispose();base.Dispose(disposing);}
    }
    public static class Engine {
        public static readonly string[] AllFeatures={"h3","reference","image","clone","background"};
        public static readonly JavaScriptSerializer Json=new JavaScriptSerializer {MaxJsonLength=64*1024*1024,RecursionLimit=128};
        public static Action<string> Log=delegate{}; public static Action<long,long> Progress=delegate{};
        [DllImport("kernel32.dll")] static extern uint SetThreadExecutionState(uint flags);
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool MoveFileEx(string existing,string destination,uint flags);
        public static string PackageDirectory = AppDomain.CurrentDomain.BaseDirectory;
        static void Relative(string relative){
            if(String.IsNullOrWhiteSpace(relative) || relative.Contains(":") || relative.Contains("\\") || relative.StartsWith("/") || relative.Split('/').Any(p=>p==".." || p=="." || p.Length==0 || p.EndsWith(".") || p.EndsWith(" ")))
                throw new IOException("离线清单路径无效："+relative);
        }
        public static string Safe(string root,string relative) {
            root=Path.GetFullPath(root).TrimEnd('\\');Relative(relative);
            string path=Path.GetFullPath(root+"\\"+relative.Replace('/',Path.DirectorySeparatorChar));
            if(!path.StartsWith(root+"\\",StringComparison.OrdinalIgnoreCase))throw new IOException("资源超出工作台目录");
            for(string current=path;current!=null;current=Path.GetDirectoryName(current))
                if((Directory.Exists(current) || File.Exists(current)) && (File.GetAttributes(current)&FileAttributes.ReparsePoint)!=0)throw new IOException("安装位置不能经过目录连接："+current);
            return path;
        }
        public static bool Present(string path,long size){return File.Exists(path) && new FileInfo(path).Length==size;}
        static string Hex(byte[] value){return BitConverter.ToString(value).Replace("-","").ToLowerInvariant();}
        public static string Hash(string path,CancellationToken token){using(var source=File.OpenRead(path))using(var hash=SHA256.Create()){var b=new byte[4*1024*1024];int n;while((n=source.Read(b,0,b.Length))>0){token.ThrowIfCancellationRequested();hash.TransformBlock(b,0,n,null,0);}hash.TransformFinalBlock(new byte[0],0,0);return Hex(hash.Hash);}}
        static void ValidateBlob(Model blob,Dictionary<string,Asset> volumes) {
            if(blob==null || blob.size<0 || blob.sha256==null || !System.Text.RegularExpressions.Regex.IsMatch(blob.sha256,"^[a-f0-9]{64}$") || blob.parts==null || blob.parts.Sum(p=>p.size)!=blob.size)throw new IOException("资源分卷清单不完整");
            foreach(var part in blob.parts){Asset volume;if(!volumes.TryGetValue(part.name,out volume) || part.offset<0 || part.size<=0 || part.offset>volume.size || part.size>volume.size-part.offset)throw new IOException("资源分卷范围无效");}
        }
        public static void Validate(Manifest m) {
            Version v;if(m==null || (m.schema!=3 && m.schema!=4) || !Version.TryParse(m.version,out v) || m.files==null || m.models==null || m.volumes==null)throw new IOException("离线资源清单版本无效");
            var volumes=new Dictionary<string,Asset>(StringComparer.OrdinalIgnoreCase);
            foreach(var volume in m.volumes){if(volume.name!=Path.GetFileName(volume.name) || !volume.name.EndsWith(".bin") || volume.size<=0)throw new IOException("分卷名称无效");Relative(volume.name);volumes.Add(volume.name,volume);}
            ValidateBlob(m.runtimeArchive,volumes);var paths=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach(var file in m.files){Relative(file.path);if(file.size<0 || !paths.Add(file.path))throw new IOException("重复资源路径");}
            foreach(var model in m.models){Relative(model.path);if(!AllFeatures.Contains(model.feature) || !m.files.Any(f=>f.model && f.path==model.path && f.size==model.size && f.sha256==model.sha256))throw new IOException("模型清单不一致");ValidateBlob(model,volumes);}
            if(m.applicationArchive!=null){ValidateBlob(m.applicationArchive,volumes);if(m.applicationFiles==null || !m.applicationFiles.Any(f=>f.path=="MiniMax-H3-Workbench.exe") || !m.applicationFiles.Any(f=>f.path=="app/server.py"))throw new IOException("完整工作台快照缺失");var applicationPaths=new HashSet<string>(StringComparer.OrdinalIgnoreCase);foreach(var file in m.applicationFiles){Relative(file.path);if(!file.application || file.model || file.size<0 || !applicationPaths.Add(file.path))throw new IOException("应用快照无效");}}
            if(m.webviewArchive!=null)ValidateBlob(m.webviewArchive,volumes);
            if(m.schema==4 && (m.applicationArchive==null || m.webviewArchive==null))throw new IOException("完整离线安装包缺少应用或 WebView2");
        }
        public static Manifest Embedded(){using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("offline.json.gz"))using(var zip=new GZipStream(stream,CompressionMode.Decompress))using(var reader=new StreamReader(zip,Encoding.UTF8)){var value=Json.Deserialize<Manifest>(reader.ReadToEnd());Validate(value);return value;}}
        public static void Resource(string name,string path){Directory.CreateDirectory(Path.GetDirectoryName(path));using(var input=Assembly.GetExecutingAssembly().GetManifestResourceStream(name))using(var output=File.Create(path)){if(input==null)throw new IOException("安装器资源缺失："+name);input.CopyTo(output);}}
        public static void WriteJson(string path,object value){Directory.CreateDirectory(Path.GetDirectoryName(path));File.WriteAllText(path+".new",Json.Serialize(value),new UTF8Encoding(false));Replace(path+".new",path);}
        public static void Replace(string part,string destination){if(!MoveFileEx(part,destination,0x1|0x8))throw new Win32Exception(Marshal.GetLastWin32Error(),"无法替换文件："+destination);}
        public static State ReadState(string root){if(String.IsNullOrWhiteSpace(root))return new State();try{string path=Safe(root,"outputs/offline-resources/state.json");return File.Exists(path)?Json.Deserialize<State>(File.ReadAllText(path,Encoding.UTF8)):new State();}catch{return new State();}}
        public static void Guard(string root,Manifest m){
            if(Directory.Exists(Path.Combine(root,".git")) || File.Exists(Path.Combine(root,".git")) || root.TrimEnd('\\')==Path.GetPathRoot(root).TrimEnd('\\'))throw new IOException("请选择已安装工作台的文件夹，不能使用源码仓库或磁盘根目录。");
            bool installed=File.Exists(Safe(root,"MiniMax-H3-Workbench.exe")) && File.Exists(Safe(root,"app/server.py"));
            if(!installed){
                if(m.applicationArchive==null)throw new IOException("未找到已安装工作台，请选择包含 MiniMax-H3-Workbench.exe 的原安装文件夹。");
                string marker=Safe(root,"outputs/offline-resources/install-target.json");bool resumed=File.Exists(marker) && File.ReadAllText(marker)==m.applicationArchive.sha256;
                if(Directory.Exists(root) && !resumed && Directory.EnumerateFileSystemEntries(root).Any(p=>Path.GetFileName(p)!="outputs" && Path.GetFileName(p)!="logs"))throw new IOException("请选择空文件夹或已有工作台，避免覆盖其他文件。");
            }
            Version installedVersion;var raw=File.Exists(Safe(root,"MiniMax-H3-Workbench.exe"))?FileVersionInfo.GetVersionInfo(Safe(root,"MiniMax-H3-Workbench.exe")).FileVersion:null;
            if(Version.TryParse(raw,out installedVersion) && new Version(installedVersion.Major,installedVersion.Minor,Math.Max(0,installedVersion.Build))>new Version(m.version))throw new IOException("工作台比此资源包更新，请使用配套新版离线包。");
        }
        public static FileStream Lock(string root){string path=Safe(root,"outputs/launcher/maintenance.lock");Directory.CreateDirectory(Path.GetDirectoryName(path));try{return new FileStream(path,FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None);}catch(IOException){throw new IOException("另一个维护程序正在操作此工作台，请等待完成。");}}
        public static void ReserveTarget(string root,Manifest m){Guard(root,m);if(m.applicationArchive!=null){string marker=Safe(root,"outputs/offline-resources/install-target.json");Directory.CreateDirectory(Path.GetDirectoryName(marker));File.WriteAllText(marker,m.applicationArchive.sha256);}}
        static ManagedFile[] SelectedFiles(Manifest m,string[] features){var models=new HashSet<string>(m.models.Where(x=>features.Contains(x.feature)).Select(x=>x.path),StringComparer.OrdinalIgnoreCase);var overrides=new HashSet<string>((m.applicationFiles??new ManagedFile[0]).Select(f=>f.path),StringComparer.OrdinalIgnoreCase);return m.files.Where(f=>(!f.model || models.Contains(f.path)) && !overrides.Contains(f.path)).Concat(m.applicationFiles??new ManagedFile[0]).ToArray();}
        static bool NeedsFile(string root,ManagedFile file,bool verifyHash,CancellationToken token){string path=Safe(root,file.path);return !Present(path,file.size) || (verifyHash && Hash(path,token)!=file.sha256);}
        static bool Critical(ManagedFile file){return file.path.StartsWith("vendor/ComfyUI/") || file.path.StartsWith("outputs/runtime/h3-python/") || file.path.StartsWith("scripts/") || file.path.EndsWith(".pth",StringComparison.OrdinalIgnoreCase);}
        public static Inspection Inspect(string root,string cache,Manifest m,string[] features,CancellationToken token,bool probeExisting=true){
            Guard(root,m);var result=new Inspection();Directory.CreateDirectory(cache);ProbeMachine(cache,token);Log("正在逐项检查应用、运行时与模型，完整文件直接复用。");
            foreach(var model in m.models.Where(x=>features.Contains(x.feature))){token.ThrowIfCancellationRequested();if(!Present(Safe(root,model.path),model.size)){result.models.Add(model);result.bytes+=model.size;result.issues.Add("需补齐："+Path.GetFileName(model.path));}}
            var selected=SelectedFiles(m,features);foreach(var file in selected.Where(f=>!f.model)){token.ThrowIfCancellationRequested();if(NeedsFile(root,file,file.application || Critical(file),token)){if(file.application)result.applicationFiles.Add(file);else result.runtimeFiles.Add(file);}}
            if(probeExisting && m.environment!=null && result.runtimeFiles.Count==0 && result.applicationFiles.Count==0 && File.Exists(Safe(root,"runtime/python/python.exe"))){
                var probe=ProbeEnvironment(root,cache,m,token);if(!String.IsNullOrEmpty(probe.hardware_error)){Log("显卡/驱动检查："+probe.hardware_error);result.issues.Add("显卡或驱动需要处理："+probe.hardware_error);}
                var prefixes=probe.repair_prefixes??new string[0];foreach(var file in selected.Where(f=>!f.model && prefixes.Any(p=>f.path.StartsWith(p,StringComparison.OrdinalIgnoreCase)))){if(file.application)result.applicationFiles.Add(file);else result.runtimeFiles.Add(file);}
            }
            result.runtime=result.runtimeFiles.Count>0;result.application=result.applicationFiles.Count>0;
            result.system=!VCInstalled() || (m.webviewArchive!=null && !WebViewInstalled());if(result.system)result.issues.Add("需补齐 Microsoft 系统运行库");
            result.bytes+=result.runtimeFiles.Sum(f=>f.size)+result.applicationFiles.Sum(f=>f.size);
            if(result.runtime)result.issues.Add("需补齐 "+result.runtimeFiles.Count+" 个运行时文件");if(result.application)result.issues.Add("需补齐 "+result.applicationFiles.Count+" 个应用文件");
            Log("检查完成：应用 "+result.applicationFiles.Count+" 项，运行时 "+result.runtimeFiles.Count+" 项，模型 "+result.models.Count+" 项需要补齐。");return result;
        }
        public static long RequiredSpace(string root,Manifest m,string[] features){try{string marker=Safe(root,"outputs/offline-resources/runtime-ready.json");bool reuse=File.Exists(marker) && File.ReadAllText(marker)==m.runtimeArchive.sha256;return (reuse?0:m.runtimeBytes)+m.applicationBytes+512L*1024*1024+m.models.Where(x=>features.Contains(x.feature) && !Present(Safe(root,x.path),x.size)).Sum(x=>x.size);}catch{return m.runtimeBytes+m.applicationBytes+m.models.Sum(x=>x.size);}}
        static int Run(string executable,string arguments,string directory,CancellationToken token,bool cancelable=true){
            var start=new ProcessStartInfo(executable,arguments){WorkingDirectory=directory,UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true};
            using(var process=Process.Start(start)){process.OutputDataReceived+=(s,e)=>{if(e.Data!=null)Log(e.Data);};process.ErrorDataReceived+=(s,e)=>{if(e.Data!=null)Log(e.Data);};process.BeginOutputReadLine();process.BeginErrorReadLine();
                var deadline=DateTime.UtcNow.AddMinutes(10);while(!process.WaitForExit(200)){if((cancelable && token.IsCancellationRequested) || DateTime.UtcNow>deadline){process.Kill();process.WaitForExit();if(cancelable)token.ThrowIfCancellationRequested();throw new IOException("环境检查超时，请查看详情日志。");}}process.WaitForExit();return process.ExitCode;}
        }
        static string PS {get{return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),@"WindowsPowerShell\v1.0\powershell.exe");}}
        static string Quote(string value){return "\""+value+"\"";}
        static void WritableDirectories(string root){
            var users=new SecurityIdentifier(WellKnownSidType.BuiltinUsersSid,null);
            string format=new DriveInfo(Path.GetPathRoot(root)).DriveFormat;
            bool supportsAcl=format.Equals("NTFS",StringComparison.OrdinalIgnoreCase) || format.Equals("ReFS",StringComparison.OrdinalIgnoreCase);
            foreach(string relative in new[]{"runtime","vendor/ComfyUI","vendor/clone-llama","models","outputs","scripts","logs","config","generated-images"}){
                string path=Safe(root,relative);Directory.CreateDirectory(path);if(!supportsAcl)continue;var security=Directory.GetAccessControl(path);
                security.AddAccessRule(new FileSystemAccessRule(users,FileSystemRights.Modify,InheritanceFlags.ContainerInherit|InheritanceFlags.ObjectInherit,PropagationFlags.None,AccessControlType.Allow));Directory.SetAccessControl(path,security);
            }
        }
        public static string Detect(){string temp=Path.Combine(Path.GetTempPath(),"MiniMaxOffline-"+Guid.NewGuid().ToString("N"));Directory.CreateDirectory(temp);try{string script=Path.Combine(temp,"guard.ps1"),result=Path.Combine(temp,"root.txt");Resource("offline-guard.ps1",script);Run(PS,"-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "+Quote(script)+" -Action Detect -Adjacent "+Quote(PackageDirectory.TrimEnd('\\'))+" -ResultFile "+Quote(result),temp,CancellationToken.None);return File.Exists(result)?File.ReadAllText(result,Encoding.UTF8).Trim():"";}finally{Directory.Delete(temp,true);}}
        static void ProbeMachine(string cache,CancellationToken token){string script=Path.Combine(cache,"offline-machine.ps1"),result=Path.Combine(cache,"machine.json");Resource("offline-guard.ps1",script);Log("正在识别显卡、显存、处理器和系统内存。");if(Run(PS,"-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "+Quote(script)+" -Action Machine -ResultFile "+Quote(result),cache,token)!=0)throw new IOException("机器配置检查失败，请查看详情。");var data=Json.Deserialize<Dictionary<string,object>>(File.ReadAllText(result,Encoding.UTF8));object summary;if(data.TryGetValue("summary",out summary))Log(Convert.ToString(summary));}
        static EnvironmentProbe ProbeEnvironment(string root,string cache,Manifest m,CancellationToken token){string script=Path.Combine(cache,"probe-existing.py"),spec=Path.Combine(cache,"probe-spec.json"),result=Path.Combine(cache,"probe-result.json");Resource("offline-verify.py",script);WriteJson(spec,new{dependency_version=m.dependency_version,profile=m.profile,environment=m.environment});Log("正在检查已有 Python、推理模块和 CUDA 小运算。");try{if(Run(Safe(root,"runtime/python/python.exe"),"-I "+Quote(script)+" "+Quote(root)+" --probe "+Quote(spec)+" "+Quote(result),root,token)==0 && File.Exists(result))return Json.Deserialize<EnvironmentProbe>(File.ReadAllText(result,Encoding.UTF8));}catch(OperationCanceledException){throw;}catch(Exception error){Log(error.Message);}Log("现有基础解释器损坏，将修复 Python 组件。");return new EnvironmentProbe{repair_prefixes=new[]{"runtime/python/"}};}
        static void CheckMedia(Manifest m,Inspection plan){var assets=new List<Model>(plan.models);if(plan.runtime)assets.Add(m.runtimeArchive);if(plan.application)assets.Add(m.applicationArchive);if(m.webviewArchive!=null && !WebViewInstalled())assets.Add(m.webviewArchive);var names=new HashSet<string>(assets.Where(a=>a!=null).SelectMany(a=>a.parts).Select(p=>p.name),StringComparer.OrdinalIgnoreCase);foreach(var volume in m.volumes.Where(v=>names.Contains(v.name))){if(!Present(Safe(PackageDirectory,volume.name),volume.size))throw new IOException("缺少或损坏本次补齐所需分卷："+volume.name+"。请将分卷与 EXE 放在同一文件夹。");}}
        static void CopyVerified(Stream source,string destination,long size,string expected,CancellationToken token,ref long done,long total){
            // Keep the temporary name short even for long CUDA header/model names.
            string part=Path.Combine(Path.GetDirectoryName(destination),".mmh3-"+Guid.NewGuid().ToString("N").Substring(0,12)+".tmp");Safe(Path.GetDirectoryName(destination),Path.GetFileName(part));Directory.CreateDirectory(Path.GetDirectoryName(destination));
            try{using(var output=new FileStream(part,FileMode.CreateNew,FileAccess.Write,FileShare.None))using(var hash=SHA256.Create()){
                var buffer=new byte[4*1024*1024];long copied=0;int n;while((n=source.Read(buffer,0,buffer.Length))>0){token.ThrowIfCancellationRequested();if(n>size-copied)throw new IOException("离线资源长度不匹配");output.Write(buffer,0,n);hash.TransformBlock(buffer,0,n,null,0);copied+=n;done+=n;Progress(done,total);}hash.TransformFinalBlock(new byte[0],0,0);if(copied!=size || Hex(hash.Hash)!=expected)throw new IOException("离线资源校验失败："+Path.GetFileName(destination));}
                Replace(part,destination);
            }catch{if(File.Exists(part))File.Delete(part);throw;}
        }
        static void InstallRuntime(string root,Manifest m,List<ManagedFile> repairs,CancellationToken token,ref long done,long total){
            Log("正在补齐 "+repairs.Count+" 个运行时文件，完整文件保持不变。");var expected=m.files.Where(f=>!f.model).ToDictionary(f=>f.path,StringComparer.OrdinalIgnoreCase);var wanted=new HashSet<string>(repairs.Select(f=>f.path),StringComparer.OrdinalIgnoreCase);
            using(var stream=new VolumeStream(PackageDirectory,m.runtimeArchive.parts))using(var zip=new ZipArchive(stream,ZipArchiveMode.Read)){
                var entries=new HashSet<string>(StringComparer.OrdinalIgnoreCase);foreach(var entry in zip.Entries){token.ThrowIfCancellationRequested();ManagedFile file;if(!expected.TryGetValue(entry.FullName,out file) || !entries.Add(entry.FullName) || entry.Length!=file.size)throw new IOException("离线环境归档包含未知或重复文件："+entry.FullName);
                    if(wanted.Contains(file.path))using(var input=entry.Open())CopyVerified(input,Safe(root,file.path),file.size,file.sha256,token,ref done,total);
                }if(entries.Count!=expected.Count)throw new IOException("离线运行环境归档缺少文件");
            }
            string marker=Safe(root,"outputs/offline-resources/runtime-ready.json");Directory.CreateDirectory(Path.GetDirectoryName(marker));File.WriteAllText(marker,m.runtimeArchive.sha256);
        }
        static void InstallApplication(string root,Manifest m,List<ManagedFile> repairs,CancellationToken token,ref long done,long total){
            Log("正在补齐 "+repairs.Count+" 个应用文件，保留完整文件、用户配置和作品。");var expected=m.applicationFiles.ToDictionary(f=>f.path,StringComparer.OrdinalIgnoreCase);var wanted=new HashSet<string>(repairs.Select(f=>f.path),StringComparer.OrdinalIgnoreCase);
            using(var stream=new VolumeStream(PackageDirectory,m.applicationArchive.parts))using(var zip=new ZipArchive(stream,ZipArchiveMode.Read)){
                var entries=new HashSet<string>(StringComparer.OrdinalIgnoreCase);foreach(var entry in zip.Entries){token.ThrowIfCancellationRequested();ManagedFile file;if(!expected.TryGetValue(entry.FullName,out file) || !entries.Add(entry.FullName) || entry.Length!=file.size)throw new IOException("应用归档无效："+entry.FullName);if(wanted.Contains(file.path))using(var input=entry.Open())CopyVerified(input,Safe(root,file.path),file.size,file.sha256,token,ref done,total);}if(entries.Count!=expected.Count)throw new IOException("应用归档缺少文件");
            }
            File.WriteAllText(Safe(root,"outputs/offline-resources/application-ready.json"),m.applicationArchive.sha256);
        }
        static bool WebViewInstalled(){foreach(var hive in new[]{RegistryHive.CurrentUser,RegistryHive.LocalMachine})foreach(var view in new[]{RegistryView.Registry32,RegistryView.Registry64})using(var registry=RegistryKey.OpenBaseKey(hive,view))using(var key=registry.OpenSubKey(@"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}")){string version=key==null?null:key.GetValue("pv") as string;if(!String.IsNullOrEmpty(version) && version!="0.0.0.0")return true;}return false;}
        static void WebView(string cache,Manifest m,CancellationToken token){if(m.webviewArchive==null || WebViewInstalled())return;Log("正在安装离线 WebView2 桌面运行库。");string file=Path.Combine(cache,"MicrosoftEdgeWebView2RuntimeInstallerX64.exe");long done=0;using(var source=new VolumeStream(PackageDirectory,m.webviewArchive.parts))CopyVerified(source,file,m.webviewArchive.size,m.webviewArchive.sha256,token,ref done,m.webviewArchive.size);int code=Run(file,"/silent /install",cache,token,false);if((code!=0 && code!=3010) || !WebViewInstalled())throw new IOException("WebView2 离线安装未通过，退出码："+code);}
        static bool VCInstalled(){
            using(var registry=RegistryKey.OpenBaseKey(RegistryHive.LocalMachine,RegistryView.Registry64))using(var key=registry.OpenSubKey(@"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"))
                return key!=null && Convert.ToInt32(key.GetValue("Installed",0))==1 && (Convert.ToInt32(key.GetValue("Major",0))>14 || (Convert.ToInt32(key.GetValue("Major",0))==14 && Convert.ToInt32(key.GetValue("Minor",0))>=44));
        }
        static void Prerequisites(string cache,Manifest manifest,CancellationToken token){
            if(VCInstalled())return;
            string file=Path.Combine(cache,"vc_redist.x64.exe");Resource("vc_redist.exe",file);if(Hash(file,token)!=manifest.vc_sha256)throw new IOException("内置 Visual C++ 运行库校验失败");Log("正在安装离线 Microsoft Visual C++ 运行库。");int code=Run(file,"/install /quiet /norestart",cache,token,false);if(code!=0 && code!=1638 && code!=3010)throw new IOException("Visual C++ 运行库安装失败："+code);if(code==3010)Log("系统运行库建议稍后重启，将继续实际 CUDA 检查。");
        }
        public static void Maintain(string root,string cache,Manifest m,string[] features,bool launch,bool forceRuntime,CancellationToken token){
            Validate(m);Guard(root,m);ReserveTarget(root,m);using(Lock(root)){SetThreadExecutionState(0x80000001);try{
                var plan=Inspect(root,cache,m,features,token,!forceRuntime);
                if(forceRuntime){var selectedRuntime=SelectedFiles(m,features).Where(f=>!f.model);plan.runtimeFiles=selectedRuntime.Where(f=>!f.application).ToList();plan.applicationFiles=selectedRuntime.Where(f=>f.application && (Critical(f) || f.path.StartsWith("runtime/"))).Concat(plan.applicationFiles).GroupBy(f=>f.path,StringComparer.OrdinalIgnoreCase).Select(g=>g.First()).ToList();plan.runtime=plan.runtimeFiles.Count>0;plan.application=plan.applicationFiles.Count>0;}
                CheckMedia(m,plan);
                long total=plan.models.Sum(x=>x.size)+plan.runtimeFiles.Sum(f=>f.size)+plan.applicationFiles.Sum(f=>f.size),done=0;
                if(new DriveInfo(Path.GetPathRoot(root)).AvailableFreeSpace<total+512L*1024*1024)throw new IOException("安装盘空间不足，请查看所需空间并释放后重试。");
                var files=SelectedFiles(m,features);var repairs=new HashSet<string>(plan.runtimeFiles.Concat(plan.applicationFiles).Select(f=>f.path).Concat(plan.models.Select(x=>x.path)),StringComparer.OrdinalIgnoreCase);
                foreach(var file in files.Where(f=>repairs.Contains(f.path))){token.ThrowIfCancellationRequested();Safe(root,file.path);}
                Directory.CreateDirectory(cache);string guard=Path.Combine(cache,"offline-guard.ps1"),manifest=Path.Combine(cache,"guard-manifest.json");Resource("offline-guard.ps1",guard);
                if(repairs.Count>0 || plan.system){
                    WriteJson(manifest,new{schema=1,application_version=m.version,files=files.Where(f=>repairs.Contains(f.path)).Select(f=>new{path=f.path,size=f.size,model=f.model,skip=false}).ToArray()});Log("正在关闭所选工作台及其生成后端；其他目录的实例保留。");
                    if(Run(PS,"-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "+Quote(guard)+" -Action Prepare -Root "+Quote(root)+" -Manifest "+Quote(manifest)+(m.applicationArchive!=null?" -AllowFresh":""),root,token,false)!=0)throw new IOException("无法关闭工作台或安装位置检查失败，请查看详情及 logs/offline-resources-guard.log。");
                    token.ThrowIfCancellationRequested();WritableDirectories(root);Prerequisites(cache,m,token);WebView(cache,m,token);
                }else Log("现有应用、运行时和模型已齐全，无需关闭或覆盖工作台。");
                if(plan.runtime)InstallRuntime(root,m,plan.runtimeFiles,token,ref done,total);
                if(plan.application)InstallApplication(root,m,plan.applicationFiles,token,ref done,total);
                foreach(var model in plan.models){token.ThrowIfCancellationRequested();Log("正在补齐模型："+Path.GetFileName(model.path));using(var source=new VolumeStream(PackageDirectory,model.parts))CopyVerified(source,Safe(root,model.path),model.size,model.sha256,token,ref done,total);}
                var active=new{schema=1,application_version=m.version,profile=m.profile,dependency_version=m.dependency_version,files=files};
                string folder=Safe(root,"outputs/offline-resources");WriteJson(Path.Combine(folder,"manifest.json"),active);string verify=Path.Combine(folder,"verify.py");Resource("offline-verify.py",verify);
                Log("正在检查便携环境和 CUDA 小运算，全程无需联网。");int code=Run(Safe(root,"runtime/python/python.exe"),"-I "+Quote(verify)+" "+Quote(root),root,token);
                if(code!=0 || !File.Exists(Path.Combine(folder,"ready.json")))throw new IOException("运行环境尚未通过检查，请查看 logs/offline-resources-verify.log；点击重试可继续修复。");
                WriteJson(Path.Combine(folder,"state.json"),new State{selectionVersion=2,features=features,ready=true});Progress(1,1);Log("离线补齐完成，现在可以重新打开工作台。");
                if(launch)Process.Start(new ProcessStartInfo(Safe(root,"MiniMax-H3-Workbench.exe")){WorkingDirectory=root,UseShellExecute=true});
            }catch{string marker=Safe(root,"outputs/offline-resources/runtime-ready.json");if(File.Exists(marker))File.Delete(marker);throw;}finally{SetThreadExecutionState(0x80000000);}}
        }
    }
}
