"""工作台局域网身份、连接配置和在线设备发现，不导入推理运行时。"""
from __future__ import annotations

import json
import ipaddress
import os
import getpass
import logging
import secrets
import socket
import threading
import time
import uuid
from pathlib import Path

LOG = logging.getLogger(__name__)
DISCOVERY_GROUP = '239.255.77.63'
DISCOVERY_PORT = 47863


def discovery_interfaces():
    import psutil
    status=psutil.net_if_stats()
    result=[]
    for name, addresses in psutil.net_if_addrs().items():
        if not status[name].isup:
            continue
        for item in addresses:
            if item.family != socket.AF_INET:
                continue
            address=ipaddress.IPv4Address(item.address)
            if not any(address in ipaddress.IPv4Network(network) for network in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
                continue
            broadcast=str(ipaddress.IPv4Network(f'{item.address}/{item.netmask}',strict=False).broadcast_address) if item.netmask else None
            result.append((item.address,broadcast))
    return result


def configure_discovery_socket(listener):
    if os.name != 'nt':
        return
    import ctypes
    from ctypes import wintypes
    ws=ctypes.WinDLL('ws2_32',use_last_error=True)
    ws.WSAIoctl.argtypes=[ctypes.c_size_t,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,
                         ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),ctypes.c_void_p,ctypes.c_void_p]
    ws.WSAIoctl.restype=ctypes.c_int
    disabled=wintypes.BOOL(0)
    returned=wintypes.DWORD()
    # 发现是无连接 UDP；不把某个广播出口的 ICMP 回复作为整个接收器的断线。
    for operation in (0x9800000C,0x9800000F):
        if ws.WSAIoctl(listener.fileno(),operation,ctypes.byref(disabled),ctypes.sizeof(disabled),
                       None,0,ctypes.byref(returned),None,None):
            raise OSError(ws.WSAGetLastError(),'配置 UDP 发现套接字失败')


class LanConfig:
    def __init__(self, root: Path):
        self.path = Path(root) / 'config/lan-collaboration.json'
        self.lock = threading.RLock()
        self.data = {'device_id': uuid.uuid4().hex, 'device_name': socket.gethostname(),
                     'user_name': getpass.getuser(), 'access_code': str(secrets.randbelow(900000) + 100000),
                     'compute_enabled': False, 'server_enabled': False, 'cluster_only': False, 'server': None,
                     'works_directory': '', 'shared_directory': ''}
        if self.path.exists():
            self.data.update(json.loads(self.path.read_text(encoding='utf-8')))
        else:
            self.save({})

    @property
    def cluster_only(self):
        data = self.data
        return data['server_enabled'] and data['cluster_only']

    def save(self, changes: dict):
        with self.lock:
            for key in ('device_name', 'user_name'):
                if key in changes and (not isinstance(changes[key], str) or not changes[key].strip()):
                    raise ValueError('设备名称和用户名称不能为空')
            if 'access_code' in changes and (not isinstance(changes['access_code'], str)
                                            or not changes['access_code'].isascii()
                                            or not changes['access_code'].isdigit()):
                raise ValueError('访问码请输入数字，可保留前导零')
            for key in ('compute_enabled', 'server_enabled', 'cluster_only'):
                if key in changes and type(changes[key]) is not bool:
                    raise ValueError('角色开关必须为布尔值')
            value = {**self.data, **changes}
            if value['server'] and value['server_enabled']:
                raise ValueError('请先断开其他服务器，再开启本机服务器')
            if value['server_enabled']:
                value['compute_enabled'] = True
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix('.json.new')
            temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
            temporary.replace(self.path)
            self.data = value
            return dict(value)


class LanDiscovery:
    def __init__(self, announce, *, port=DISCOVERY_PORT):
        self.announce = announce
        self.port = port
        self.peers = {}
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = None
        self.error = ''

    def receive(self, value: dict, address: str, own_id=None):
        if value.get('protocol') != 'minimax-lan-v1' or value.get('device_id') == (own_id if own_id is not None else self.announce()['device_id']):
            return
        # 广播报文只携带公开身份；连接凭据不参与发现。
        peer = {key: value.get(key) for key in ('device_id', 'device_name', 'user_name', 'compute_enabled',
                                               'server_enabled', 'busy', 'assistant_available', 'assistant_running', 'shared_directory', 'port')}
        peer.update(address=address, base_url=f"http://{address}:{int(peer['port'])}", last_seen=time.monotonic())
        with self.lock:
            self.peers[peer['device_id']] = peer

    def devices(self):
        now = time.monotonic()
        with self.lock:
            return [dict(peer) for peer in self.peers.values() if now - peer['last_seen'] < 8]

    def start(self):
        if self.thread:
            return
        def run():
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as listener:
                    configure_discovery_socket(listener)
                    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    listener.bind(('', self.port))
                    interfaces=discovery_interfaces()
                    for address,_ in interfaces:
                        listener.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                                            socket.inet_aton(DISCOVERY_GROUP)+socket.inet_aton(address))
                    listener.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1)
                    listener.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
                    listener.settimeout(.5)
                    next_send = 0
                    while not self.stop_event.is_set():
                        if time.monotonic() >= next_send:
                            announcement={'protocol':'minimax-lan-v1',**self.announce()}
                            body=json.dumps(announcement).encode()
                            for address,broadcast in interfaces:
                                listener.setsockopt(socket.IPPROTO_IP,socket.IP_MULTICAST_IF,socket.inet_aton(address))
                                listener.sendto(body,(DISCOVERY_GROUP,self.port))
                                if broadcast:listener.sendto(body,(broadcast,self.port))
                            next_send = time.monotonic() + 2
                        try:
                            data, sender = listener.recvfrom(8192)
                            address=sender[0]
                            value=json.loads(data)
                            self.receive(value,address,announcement['device_id'])
                            if value.get('protocol')=='minimax-lan-v1' and (value.get('discovery_query') or value.get('port')==0) and announcement.get('server_enabled'):
                                listener.sendto(body,sender)
                        except socket.timeout:
                            pass
                        except (ValueError, KeyError, TypeError):
                            LOG.debug('忽略非工作台设备报文')
            except OSError as exc:
                self.error = f'局域网设备发现失败：{exc}'
                LOG.warning('%s', self.error)
        self.thread = threading.Thread(target=run, daemon=True, name='lan-discovery')
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=2)
