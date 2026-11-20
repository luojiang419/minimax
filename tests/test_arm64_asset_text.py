"""固定资源哈希必须与魔塔 Git 小文本的 LF 字节一致。"""
from scripts.build_arm64_dependencies import copy_tool


def test_public_text_hash_uses_lf_without_changing_content(tmp_path):
    source=tmp_path/'License.txt';target=tmp_path/'out/License.txt'
    source.write_bytes('License\r\n许可内容\r\nNo extra trimming.  \r\n'.encode('utf-8'))
    copy_tool(source,target)
    assert target.read_bytes()=='License\n许可内容\nNo extra trimming.  \n'.encode('utf-8')
    assert b'\r\n' in source.read_bytes()


def test_native_binary_must_keep_all_original_bytes(tmp_path):
    source=tmp_path/'7z.exe';target=tmp_path/'out/7z.exe'
    source.write_bytes(b'MZ\x00\xff\r\n\x00')
    copy_tool(source,target)
    assert target.read_bytes()==source.read_bytes()
