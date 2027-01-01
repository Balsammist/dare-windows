// One portable session. The GUI cannot supply a command line, config or file name.
using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Linq;
using System.Collections.Generic;

[assembly:System.Reflection.AssemblyTitle("Dare TUN")]
[assembly:System.Reflection.AssemblyDescription("Dare TUN session watchdog")]

static class TunGuard {
    const string Pin = "91252a65f22b21fe9185872f38b58e793c994bd2a3749df2327612c827eef292";
    const string Device = "DareTun";
    static readonly string Runtime = AppDomain.CurrentDomain.BaseDirectory;
    static readonly IntPtr Null = IntPtr.Zero;
    static readonly Encoding Utf8 = new UTF8Encoding(false);
    const uint Timeout = 258;

    [DllImport("kernel32")] static extern IntPtr OpenProcess(uint access, bool inherit, int pid);
    [DllImport("kernel32")] static extern bool DuplicateHandle(IntPtr source, IntPtr value, IntPtr dest,
        out IntPtr handle, uint access, bool inherit, uint options);
    [DllImport("kernel32")] static extern bool CloseHandle(IntPtr h);
    [DllImport("kernel32")] static extern uint WaitForSingleObject(IntPtr h, uint ms);
    [DllImport("kernel32")] static extern bool SetEvent(IntPtr h);
    [DllImport("kernel32")] static extern IntPtr CreateJobObject(IntPtr attr, string name);
    [DllImport("kernel32")] static extern bool SetInformationJobObject(IntPtr job, int kind, byte[] data, int size);
    [DllImport("kernel32")] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [DllImport("kernel32")] static extern bool TerminateProcess(IntPtr process, int code);
    [DllImport("kernel32")] static extern uint ResumeThread(IntPtr thread);
    [DllImport("kernel32")] static extern bool AttachConsole(uint pid);
    [DllImport("kernel32")] static extern bool FreeConsole();
    [DllImport("kernel32")] static extern bool SetConsoleCtrlHandler(IntPtr handler, bool ignore);
    [DllImport("kernel32")] static extern bool GenerateConsoleCtrlEvent(uint type, uint group);
    [DllImport("kernel32",CharSet=CharSet.Unicode)] static extern bool CreateProcess(string exe,
        StringBuilder args, IntPtr pa, IntPtr ta, bool inherit, uint flags, IntPtr env,
        string cwd, byte[] startup, out ProcessInfo pi);
    [StructLayout(LayoutKind.Sequential)] struct ProcessInfo {
        public IntPtr Process, Thread;
        public uint Pid, Tid;
    }
    [DllImport("iphlpapi")] static extern uint GetExtendedTcpTable(IntPtr table, ref int size,
        bool order, int family, int kind, uint reserved);

    // TCP_TABLE_OWNER_PID_LISTENER, IPv4. Require the exact loopback listener.
    static int Listener(int port) {
        int size = 0;
        GetExtendedTcpTable(Null, ref size, false, 2, 3, 0);
        if (size < 4 || size > 16777216) return 0;
        IntPtr buf = Marshal.AllocHGlobal(size);
        try {
            if (GetExtendedTcpTable(buf, ref size, false, 2, 3, 0) != 0) return 0;
            int count = Marshal.ReadInt32(buf);
            for (int i=0; i<count; ++i) {
                int row=4+24*i;
                if (Marshal.ReadInt32(buf,row+4)==0x0100007f &&
                    Marshal.ReadByte(buf,row+8)*256+Marshal.ReadByte(buf,row+9)==port)
                    return Marshal.ReadInt32(buf,row+20);
            }
            return 0;
        } finally { Marshal.FreeHGlobal(buf); }
    }

    static string Config(int port, bool enabled) {
        // Keep local networks and established SSH sessions on their original routes.
        var excluded = new HashSet<string> {
            "127.0.0.0/8","10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","169.254.0.0/16",
            "224.0.0.0/4","::1/128","fe80::/10","ff00::/8"
        };
        foreach (var c in IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpConnections()) {
            if (c.State != TcpState.Established || (c.LocalEndPoint.Port!=22 && c.RemoteEndPoint.Port!=22)) continue;
            IPAddress ip=c.RemoteEndPoint.Address;
            if (!IPAddress.IsLoopback(ip) && !ip.IsIPv6LinkLocal)
                excluded.Add(ip+(ip.AddressFamily==AddressFamily.InterNetwork ? "/32" : "/128"));
        }
        return @"mode: rule
log-level: warning
ipv6: true
find-process-mode: strict
profile:
  store-selected: false
tun:
  enable: " + (enabled?"true":"false") + @"
  device: " + Device + @"
  stack: gvisor
  auto-route: true
  auto-detect-interface: true
  strict-route: true
  inet6-address: ['fdfe:dcba:9876::1/126']
  dns-hijack: ['any:53', 'tcp://any:53']
  route-exclude-address: ['" + string.Join("','",excluded) + @"']
dns:
  enable: true
  ipv6: true
  enhanced-mode: fake-ip
  fake-ip-range: 198.18.0.1/16
  fake-ip-range6: fc00:da4e::1/64
  fake-ip-filter: ['+.local','+.lan','localhost','+.home.arpa']
  nameserver: ['https://1.1.1.1/dns-query#Dare']
proxies:
  - {name: Dare, type: socks5, server: 127.0.0.1, port: " + port + @", udp: true}
rules:
  - PROCESS-NAME,mihomo.exe,DIRECT
  - PROCESS-NAME,tor.exe,DIRECT
  - PROCESS-NAME,lyrebird.exe,DIRECT
  - PROCESS-NAME,conjure-client.exe,DIRECT
  - PROCESS-NAME,Throne.exe,DIRECT
  - PROCESS-NAME,ThroneCore.exe,DIRECT
  - PROCESS-NAME,sing-box.exe,DIRECT
  - PROCESS-NAME,xray.exe,DIRECT
  - PROCESS-NAME,v2ray.exe,DIRECT
  - PROCESS-NAME,qbittorrent.exe,DIRECT
  - PROCESS-NAME,qbittorrent-nox.exe,DIRECT
  - PROCESS-NAME,utorrent.exe,DIRECT
  - PROCESS-NAME,bittorrent.exe,DIRECT
  - PROCESS-NAME,transmission-qt.exe,DIRECT
  - PROCESS-NAME,transmission-daemon.exe,DIRECT
  - PROCESS-NAME,deluge.exe,DIRECT
  - PROCESS-NAME,deluged.exe,DIRECT
  - PROCESS-NAME,tixati.exe,DIRECT
  - PROCESS-NAME,biglybt.exe,DIRECT
  - PROCESS-NAME,ssh.exe,DIRECT
  - DST-PORT,22,DIRECT
  - MATCH,Dare
";
    }

    static bool Trusted(string file) {
        using (var input=File.OpenRead(file))
        using (var sha=SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(input)).Replace("-","").ToLowerInvariant()==Pin;
    }

    static IntPtr Event(IntPtr owner, string value, uint rights) {
        IntPtr handle;
        if (!DuplicateHandle(owner,new IntPtr(long.Parse(value)),new IntPtr(-1),out handle,rights,false,0))
            throw new InvalidOperationException();
        return handle;
    }

    static bool Present() {
        return NetworkInterface.GetAllNetworkInterfaces().Any(n=>n.Name.Equals(Device,StringComparison.OrdinalIgnoreCase));
    }

    static bool Online() {
        return NetworkInterface.GetAllNetworkInterfaces().Any(n=>
            n.Name==Device && n.OperationalStatus==OperationalStatus.Up &&
            n.GetIPProperties().UnicastAddresses.Any(a=>a.Address.AddressFamily==AddressFamily.InterNetwork));
    }

    static int Run(string dir, int port, IntPtr owner, IntPtr pulse, IntPtr stop, IntPtr ready,
                   IntPtr core, int pid, bool trial, bool rehearsal) {
        string exe=Path.Combine(dir,"mihomo.exe");
        File.Copy(Path.Combine(Runtime,"mihomo.exe"),exe,false);
        if (!Trusted(exe)) return 11;
        File.WriteAllText(Path.Combine(dir,"config.yaml"),Config(port,!rehearsal),Utf8);
        if (!rehearsal && Present()) return 12;
        if (WaitForSingleObject(stop,0)!=Timeout || WaitForSingleObject(pulse,0)!=0 ||
            WaitForSingleObject(owner,0)!=Timeout || WaitForSingleObject(core,0)!=Timeout) return 13;

        IntPtr job=CreateJobObject(Null,null);
        if (job==Null) return 14;
        var pi = new ProcessInfo();
        try {
            // JOBOBJECT_EXTENDED_LIMIT_INFORMATION on x64, KILL_ON_JOB_CLOSE.
            var limits=new byte[144];
            BitConverter.GetBytes(0x2000).CopyTo(limits,16);
            if (!SetInformationJobObject(job,9,limits,limits.Length)) return 14;
            // STARTUPINFOW on x64. Dedicated hidden console for graceful Ctrl+C.
            var startup=new byte[104];
            startup[0]=104;
            startup[60]=1;
            var args=new StringBuilder("\""+exe+"\" -d . -f config.yaml");
            // Never pass the caller's proxy, tracing or DLL search environment to the core.
            string system=Environment.SystemDirectory;
            string env="PATH="+system+"\0SystemRoot="+Path.GetDirectoryName(system)+"\0TEMP="+dir+"\0TMP="+dir+"\0\0";
            IntPtr block=Marshal.StringToHGlobalUni(env);
            try {
                if (!CreateProcess(exe,args,Null,Null,false,0x414,block,dir,startup,out pi)) return 14;
            } finally { Marshal.FreeHGlobal(block); }
            if (!AssignProcessToJobObject(job,pi.Process) || ResumeThread(pi.Thread)==uint.MaxValue) {
                TerminateProcess(pi.Process,1);
                return 14;
            }
            Stopwatch elapsed=Stopwatch.StartNew(), lease=Stopwatch.StartNew();
            bool up=false;
            while (true) {
                if (WaitForSingleObject(pi.Process,200)!=Timeout) return 15;
                if (WaitForSingleObject(stop,0)!=Timeout) return 0;
                if (WaitForSingleObject(owner,0)!=Timeout) return 16;
                if (WaitForSingleObject(core,0)!=Timeout || Listener(port)!=pid) return 17;
                if (WaitForSingleObject(pulse,0)==0) lease.Restart();
                if (lease.ElapsedMilliseconds>15000) return 18;
                if (trial && elapsed.ElapsedMilliseconds>75000) return 19;
                if (rehearsal || Online()) {
                    if (!up) up=SetEvent(ready);
                } else if (up) return 22;
                if (!up && elapsed.ElapsedMilliseconds>20000) return 20;
            }
        } finally {
            if (pi.Process!=Null && WaitForSingleObject(pi.Process,0)==Timeout && AttachConsole(pi.Pid)) {
                SetConsoleCtrlHandler(Null,true);
                GenerateConsoleCtrlEvent(0,0);
                WaitForSingleObject(pi.Process,2500);
                FreeConsole();
            }
            CloseHandle(job);
            if (pi.Process!=Null) {
                WaitForSingleObject(pi.Process,3000);
                CloseHandle(pi.Process);
                CloseHandle(pi.Thread);
            }
        }
    }

    static int Main(string[] args) {
        try {
            bool admin=new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator);
            if (!admin && args.Length==1 && args[0]=="check") {
                File.WriteAllText(Path.Combine(Environment.CurrentDirectory,"check.yaml"),Config(12345,true),Utf8);
                return 0;
            }
            if (args.Length!=6) return 10;
            bool rehearsal=args[0]=="rehearse";
            if (admin==rehearsal || (!rehearsal && args[0]!="start" && args[0]!="trial")) return 10;
            ushort port=ushort.Parse(args[1]);
            int pid=Listener(port);
            if (pid<=0) return 17;
            var router=Process.GetProcessById(pid);
            if (!string.Equals(router.MainModule.FileName,Path.Combine(Runtime,"mihomo.exe"),StringComparison.OrdinalIgnoreCase)
                || !Trusted(router.MainModule.FileName)) return 11;
            IntPtr owner=OpenProcess(0x100040,false,int.Parse(args[2]));
            if (owner==Null) return 16;
            IntPtr pulse=Event(owner,args[3],0x100000), stop=Event(owner,args[4],0x100000), ready=Event(owner,args[5],2);
            IntPtr core=OpenProcess(0x100000,false,pid);
            if (core==Null) return 17;
            bool acquired;
            using (var mutex=new Mutex(true,@"Global\DareTunSession",out acquired)) {
                if (!acquired) return 12;
                string folder=Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
                if (rehearsal) folder=Environment.CurrentDirectory;
                string dir=Path.Combine(folder,"DareTun-"+Guid.NewGuid().ToString("N"));
                var acl=new DirectorySecurity();
                acl.SetAccessRuleProtection(true,false);
                foreach (var sid in new [] {new SecurityIdentifier(WellKnownSidType.LocalSystemSid,null),
                    admin?new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid,null):WindowsIdentity.GetCurrent().User})
                    acl.AddAccessRule(new FileSystemAccessRule(sid,FileSystemRights.FullControl,
                        InheritanceFlags.ContainerInherit|InheritanceFlags.ObjectInherit,PropagationFlags.None,AccessControlType.Allow));
                Directory.CreateDirectory(dir,acl);
                int result;
                try { result=Run(dir,port,owner,pulse,stop,ready,core,pid,args[0]=="trial",rehearsal); }
                finally { Directory.Delete(dir,true); }
                // Auto-route and DNS are scoped to this ephemeral adapter. Never reset other interfaces.
                if (!rehearsal && result!=12) {
                    for (int i=0; i<25 && Present(); ++i) Thread.Sleep(200);
                    if (Present()) return 23;
                }
                return result;
            }
        } catch { return 21; }
    }
}
