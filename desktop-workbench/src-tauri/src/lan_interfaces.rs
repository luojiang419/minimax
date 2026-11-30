//! 局域网发现使用每个已连接 IPv4 网卡，不依赖 VPN 改写后的默认出口。
use std::net::Ipv4Addr;

pub struct Interface {
    pub address: Ipv4Addr,
    pub broadcast: Option<Ipv4Addr>,
}

fn interface(address: Ipv4Addr, prefix: u8) -> Interface {
    let broadcast = (1..=30).contains(&prefix).then(|| {
        Ipv4Addr::from(u32::from(address) | (u32::MAX >> prefix))
    });
    Interface { address, broadcast }
}

#[cfg(windows)]
pub fn interfaces() -> Result<Vec<Interface>, String> {
    use windows_sys::Win32::{
        NetworkManagement::{
            IpHelper::{GetAdaptersAddresses, IP_ADAPTER_ADDRESSES_LH, GAA_FLAG_SKIP_ANYCAST,
                GAA_FLAG_SKIP_MULTICAST, GAA_FLAG_SKIP_DNS_SERVER, IP_ADAPTER_NO_MULTICAST},
            Ndis::IfOperStatusUp,
        },
        Networking::WinSock::{AF_INET, SOCKADDR_IN},
    };
    let flags=GAA_FLAG_SKIP_ANYCAST|GAA_FLAG_SKIP_MULTICAST|GAA_FLAG_SKIP_DNS_SERVER;
    unsafe {
        let mut size=0;
        GetAdaptersAddresses(AF_INET as u32,flags,std::ptr::null(),std::ptr::null_mut(),&mut size);
        let mut buffer=vec![0u64;(size as usize+7)/8];
        let mut adapter=buffer.as_mut_ptr().cast::<IP_ADAPTER_ADDRESSES_LH>();
        let result=GetAdaptersAddresses(AF_INET as u32,flags,std::ptr::null(),adapter,&mut size);
        if result!=0{return Err(format!("读取局域网网卡失败：{result}"));}
        let mut values=Vec::new();
        while !adapter.is_null(){
            let item=&*adapter;
            if item.OperStatus==IfOperStatusUp && item.Anonymous2.Flags&IP_ADAPTER_NO_MULTICAST==0 {
                let mut unicast=item.FirstUnicastAddress;
                while !unicast.is_null(){
                    let value=&*unicast;
                    if !value.Address.lpSockaddr.is_null() && (*value.Address.lpSockaddr).sa_family==AF_INET {
                        let socket=&*value.Address.lpSockaddr.cast::<SOCKADDR_IN>();
                        let address=Ipv4Addr::from(socket.sin_addr.S_un.S_addr.to_ne_bytes());
                        if address.is_private() && !address.is_loopback() && !address.is_link_local(){
                            values.push(interface(address,value.OnLinkPrefixLength));
                        }
                    }
                    unicast=value.Next;
                }
            }
            adapter=item.Next;
        }
        Ok(values)
    }
}

#[cfg(not(windows))]
pub fn interfaces() -> Result<Vec<Interface>, String> {
    Ok(vec![Interface {address:Ipv4Addr::UNSPECIFIED,broadcast:None}])
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn broadcast_uses_each_interface_prefix(){
        assert_eq!(interface(Ipv4Addr::new(192,168,0,90),24).broadcast,Some(Ipv4Addr::new(192,168,0,255)));
        assert_eq!(interface(Ipv4Addr::new(172,29,160,1),20).broadcast,Some(Ipv4Addr::new(172,29,175,255)));
        assert_eq!(interface(Ipv4Addr::new(10,10,10,2),32).broadcast,None);
    }
    #[test]
    fn reads_connected_ipv4_interfaces(){
        for item in interfaces().unwrap(){assert!(!item.address.is_loopback());}
    }
}

#[cfg(windows)]
pub fn configure_socket(socket:&std::net::UdpSocket)->Result<(),String>{
    use std::os::windows::io::AsRawSocket;
    use windows_sys::Win32::Networking::WinSock::{WSAIoctl,WSAGetLastError,SIO_UDP_CONNRESET,SIO_UDP_NETRESET};
    let disabled=0u32;
    let mut returned=0u32;
    for operation in [SIO_UDP_CONNRESET,SIO_UDP_NETRESET]{
        let status=unsafe{WSAIoctl(socket.as_raw_socket() as usize,operation,
            (&disabled as *const u32).cast(),4,std::ptr::null_mut(),0,&mut returned,std::ptr::null_mut(),None)};
        if status!=0{return Err(format!("配置 UDP 发现套接字失败：{}",unsafe{WSAGetLastError()}));}
    }
    Ok(())
}

#[cfg(not(windows))]
pub fn configure_socket(_socket:&std::net::UdpSocket)->Result<(),String>{Ok(())}
