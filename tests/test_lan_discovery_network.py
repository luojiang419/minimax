"""验证多网卡发现与客户端主动查询的单播响应。"""
import json
import socket
from types import SimpleNamespace
import uuid

import pytest

from app.lan_config import LanDiscovery, discovery_interfaces
from tests.test_lan_collaboration import free_port


def test_discovers_all_connected_private_ipv4_interfaces(monkeypatch):
    import psutil
    addresses={
        'ethernet':[SimpleNamespace(family=socket.AF_INET,address='192.168.0.24',netmask='255.255.255.0')],
        'vpn':[SimpleNamespace(family=socket.AF_INET,address='192.168.111.12',netmask='255.255.255.0')],
        'proxy':[SimpleNamespace(family=socket.AF_INET,address='198.18.0.1',netmask='255.255.255.252')],
        'off':[SimpleNamespace(family=socket.AF_INET,address='10.1.2.3',netmask='255.255.255.0')],
    }
    monkeypatch.setattr(psutil,'net_if_addrs',lambda:addresses)
    monkeypatch.setattr(psutil,'net_if_stats',lambda:{key:SimpleNamespace(isup=key!='off') for key in addresses})
    assert discovery_interfaces()==[('192.168.0.24','192.168.0.255'),('192.168.111.12','192.168.111.255')]


@pytest.mark.parametrize('query',[True,False])
def test_server_replies_to_probe_without_client_multicast_membership(query):
    port=free_port(socket.SOCK_DGRAM)
    server_id='server-'+uuid.uuid4().hex
    discovery=LanDiscovery(lambda:{'device_id':server_id,'device_name':'真实 UDP 服务器',
                                  'server_enabled':True,'compute_enabled':True,'port':47864},port=port)
    discovery.start()
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as client:
            client.bind(('127.0.0.1',0));client.settimeout(4)
            probe={'protocol':'minimax-lan-v1','device_id':'probe-'+uuid.uuid4().hex,'port':0,'discovery_query':query}
            client.sendto(json.dumps(probe).encode(),('127.0.0.1',port))
            packet,address=client.recvfrom(8192);reply=json.loads(packet)
            assert reply['server_enabled'] and reply['port']==47864
            assert reply['protocol']=='minimax-lan-v1'
            assert 'access_code' not in reply and 'discovery_query' not in reply
    finally:
        discovery.stop()

def test_packet_receive_uses_existing_device_identity():
    def expensive_metadata():
        raise AssertionError('接收报文不应重复枚举网卡或读取服务器运行信息')
    discovery=LanDiscovery(expensive_metadata)
    for _ in range(20):
        discovery.receive({'protocol':'minimax-lan-v1','device_id':'server','port':47864},'192.168.0.24','client')
    assert discovery.devices()[0]['address']=='192.168.0.24'
